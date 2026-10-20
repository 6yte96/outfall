"""The training plan's hardware decisions, pinned without a GPU.

Nothing here imports torch: `worker_train` defers those imports into the
functions that need them, so the parts that decide *what* and *how* to train can
be tested on a machine that cannot train at all. They matter because both
failures are silent — bf16 on a T4, and a LoRA target list that matches no
module — and a silent training failure costs a whole run to discover.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from outfall.core import worker_train
from outfall.core.runners.hardware import HardwareProbe


def _probe(gpu_memory_gb: float, mem_gb: float) -> HardwareProbe:
    return HardwareProbe(
        gpu=True,
        gpu_name="Test GPU",
        gpu_memory_gb=gpu_memory_gb,
        cpu_cores=8,
        cuda_available=True,
        mem_gb=mem_gb,
    )


def test_a_t4_gets_fp16_not_bf16(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turing and Pascal have no bf16, and asking for it fails quietly."""
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(16.0, 30.0))
    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: False)
    assert worker_train.plan_model().dtype == "float16"

    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: True)
    assert worker_train.plan_model().dtype == "bfloat16"


def test_the_bf16_probe_asks_the_device_not_the_emulation_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`is_bf16_supported()` said True on a T4, and the v10 run planned bf16.

    It answers "can CUDA emulate bf16", which every CUDA-11 card can. The
    capability is the question that matters: native from Ampere (8.0).
    """
    import sys
    import types

    def fake_torch(major: int, emulated: bool) -> types.ModuleType:
        cuda = types.SimpleNamespace(
            is_available=lambda: True,
            current_device=lambda: 0,
            get_device_capability=lambda index: (major, 0),
            is_bf16_supported=lambda **_: emulated,
        )
        module = types.ModuleType("torch")
        module.cuda = cuda
        return module

    monkeypatch.setitem(sys.modules, "torch", fake_torch(7, True))
    assert worker_train._bf16_supported() is False, "Turing: emulated, not native"

    monkeypatch.setitem(sys.modules, "torch", fake_torch(8, False))
    assert worker_train._bf16_supported() is True, "Ampere"


def test_the_ladder_prefers_the_worker_the_product_ships(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 16GB card trains phi4-mini — the base the worker actually runs as.

    Tuning one model and quantising another is two different models, so the
    ladder has to choose the product's base whenever the machine can hold it.
    """
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(16.0, 32.0))
    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: False)
    assert worker_train.plan_model().base_model == "microsoft/Phi-4-mini-instruct"

    # 8GB does not hold it, and the ladder falls back rather than failing.
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(8.0, 16.0))
    assert worker_train.plan_model().base_model == "Qwen/Qwen2.5-1.5B-Instruct"


def test_an_explicit_base_is_never_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(16.0, 32.0))
    plan = worker_train.plan_model(base_override="someone/tiny-model")
    assert plan.base_model == "someone/tiny-model"


class _FakeModel:
    """Just enough of a model for `lora_targets`, which only reads names."""

    def __init__(self, *names: str) -> None:
        self._names = names

    def named_modules(self) -> list[tuple[str, None]]:
        return [(f"model.layers.0.{name}", None) for name in self._names]


def test_lora_targets_are_asked_of_the_model() -> None:
    """Phi fuses its projections; a Llama-shaped list matches nothing and raises.

    Driving the list from the names the model actually has is the only
    version-proof way to keep a phi4-mini run from dying on its first step.
    """
    phi = worker_train.lora_targets(_FakeModel("qkv_proj", "o_proj", "gate_up_proj", "down_proj"))
    assert phi == ["qkv_proj", "o_proj", "gate_up_proj", "down_proj"]

    llama = worker_train.lora_targets(
        _FakeModel("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
    )
    assert llama == ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]

    assert worker_train.lora_targets(_FakeModel("embed_tokens")) == []


def test_the_turn_terminator_is_the_one_the_host_stops_on() -> None:
    """`<|end|>`, not the tokenizer's `eos_token`.

    Phi's eos is `<|endoftext|>` (199999) while the chat template closes every
    turn with `<|end|>` (200020), and the completions host stops on exactly that
    string. Training on eos teaches a terminator the runtime never stops on, so
    the model generates past its own turn — into the fabricated continuation the
    stock model already produces. Found by the pre-flight tokenizer check, before
    any GPU was spent.
    """
    from outfall.providers.local.completion_host import STOP_SEQUENCES

    assert worker_train.TURN_END in STOP_SEQUENCES
    assert worker_train.TURN_END != "<|endoftext|>"


def test_the_window_holds_the_longest_rendered_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """The six-tool fixture measures 524 prompt tokens (real tokenizer, 2026-10-19).

    A window under that truncates the tools block itself, so the row trains the
    model on half a fixture. The old 512 — a 10GB card, and the CPU path at 384 —
    did exactly that. Pinned as a floor; the numbers may move up freely.
    """
    measured = 524
    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: False)
    for name, probe in (
        ("16GB", lambda: _probe(16.0, 32.0)),
        ("10GB", lambda: _probe(10.0, 32.0)),
        ("cpu", lambda: HardwareProbe(gpu=False, cpu_cores=8, mem_gb=32.0)),
    ):
        monkeypatch.setattr(worker_train.hardware, "probe", probe)
        plan = worker_train.plan_model()
        assert plan.max_length > measured, (name, plan.max_length)


# The real phi4-mini-instruct config, as far as the size estimate reads it.
_PHI4_MINI_CONFIG = {
    "hidden_size": 3072,
    "vocab_size": 200064,
    "num_hidden_layers": 32,
    "intermediate_size": 8192,
    "num_attention_heads": 24,
    "num_key_value_heads": 8,
    "head_dim": 128,
    "hidden_act": "silu",
    "tie_word_embeddings": True,
}


def test_a_local_base_is_sized_from_its_config_not_its_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A mounted model is a *path*, and the last segment is a version number.

    `/kaggle/input/…/official-from-huggingface/1` reads as 1.0B from its name,
    which flips lr to 5e-5 and epochs to 4 — the recipe the half-billion bases
    get. The config says 3.8B, so phi4-mini is trained the way phi4-mini is
    trained. Both mistakes are silent: the run finishes either way.
    """
    model = tmp_path / "phi-4-mini-instruct" / "official-from-huggingface" / "1"
    model.mkdir(parents=True)
    (model / "config.json").write_text(json.dumps(_PHI4_MINI_CONFIG), encoding="utf-8")
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(16.0, 32.0))
    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: False)

    plan = worker_train.plan_model(base_override=str(model))
    assert plan.base_model == str(model)
    assert plan.params_b > 1.5, plan.params_b
    assert plan.learning_rate == 1e-4
    assert plan.epochs == 3


def test_a_big_base_on_a_16gb_card_checkpoints_activations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Measured: phi4-mini at batch 2 x 768 reached 14.33GB of a 14.56GB T4.

    It OOM'd on the first backward. The plan counted the 200k-vocab logits and not
    the activations of an un-checkpointed backward, so the fix is a rule the plan
    can state: weights are 2 bytes per parameter, and above ~45% of the card there
    is no room for the rest.

    Then the measurement came back and said the batch was never the variable: batch
    1 with checkpointing on, base frozen, 23.1M trainable of 3.86B, still 14.33GB.
    Seven-point-seven GB of fp16 weights is the wall. So the same rule also loads
    the base nf4 4-bit for training — 2.0GB instead of 7.7GB — and the export still
    merges into an fp16 base, so the shipped GGUF is unchanged.
    """
    model = tmp_path / "phi-4-mini-instruct"
    model.mkdir()
    (model / "config.json").write_text(json.dumps(_PHI4_MINI_CONFIG), encoding="utf-8")
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(16.0, 32.0))
    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: False)

    plan = worker_train.plan_model(base_override=str(model))
    assert plan.device == "cuda"
    assert plan.gradient_checkpointing is True
    assert plan.load_in_4bit is True
    assert "nf4 4-bit" in plan.describe()
    assert "checkpointing   on" in plan.describe()
    # 7.6GB of weights plus ~2.4GB of logits per sequence: one at a time, and the
    # accumulation keeps the effective batch where the recipe put it.
    assert plan.batch_size == 1, plan.batch_size
    assert plan.batch_size * plan.grad_accum == 16

    # A base that leaves the card room does not pay either cost: 1.5B.
    small = worker_train.plan_model(base_override="Qwen/Qwen2.5-1.5B-Instruct")
    assert small.gradient_checkpointing is False
    assert small.load_in_4bit is False
    assert small.batch_size == 2, small.batch_size
    assert "checkpointing   off" in small.describe()


def test_a_big_base_on_cpu_is_told_it_is_hours_not_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A GPU-flagged Kaggle kernel that gets 4 CPU cores still starts the run.

    It reported "tens of minutes per epoch" for a 3.8B base whose real cost is a day
    per epoch, which is how a run dies at the 12-hour limit with nothing to show.
    The plan knows the size, so the warning has to say it.
    """
    monkeypatch.setattr(
        worker_train.hardware, "probe", lambda: HardwareProbe(gpu=False, cpu_cores=4, mem_gb=31.0)
    )
    monkeypatch.setenv("OUTFALL_BASE_MODEL", "/mounted/phi-4-mini-instruct/3.8B")

    plan = worker_train.plan_model()
    assert plan.device == "cpu"
    assert any("tens of hours" in warning for warning in plan.warnings), plan.warnings

    monkeypatch.delenv("OUTFALL_BASE_MODEL")
    small = worker_train.plan_model(base_override="Qwen/Qwen2.5-0.5B-Instruct")
    assert any("tens of minutes" in warning for warning in small.warnings), small.warnings


def test_the_env_var_is_a_way_in_but_an_argument_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """`OUTFALL_BASE_MODEL` exists for callers that cannot pass an argument."""
    monkeypatch.setattr(worker_train.hardware, "probe", lambda: _probe(16.0, 32.0))
    monkeypatch.setattr(worker_train, "_bf16_supported", lambda: False)
    monkeypatch.setenv("OUTFALL_BASE_MODEL", "/mounted/phi-4-mini")
    assert worker_train.plan_model().base_model == "/mounted/phi-4-mini"
    assert worker_train.plan_model(base_override="someone/tiny").base_model == "someone/tiny"
    monkeypatch.delenv("OUTFALL_BASE_MODEL")
    assert worker_train.plan_model().base_model == "microsoft/Phi-4-mini-instruct"


def _stub(path: Path, body: str) -> Path:
    """An executable stand-in for a llama.cpp tool."""
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_export_gguf_offline_uses_the_converter_it_is_given(tmp_path: Path) -> None:
    """No clone, no pip: a converter that was mounted instead of fetched.

    The kernel has no network at all — DNS fails for every host — so one `git
    clone` left in the export step costs the whole run its artifact.
    """
    work = tmp_path / "worker"
    (work / "merged").mkdir(parents=True)
    converter = tmp_path / "tools"
    converter.mkdir()
    _stub(
        converter / "convert_hf_to_gguf.py",
        "import sys\nargs = sys.argv[1:]\n"
        "open(args[args.index('--outfile') + 1], 'wb').write(b'GGUF' + b'\\0' * 32)\n",
    )
    (converter / "gguf-py").mkdir()

    out = worker_train.export_gguf(work, "local/model", converter_dir=converter)
    assert out["ok"] is True, out
    assert Path(out["gguf"]).name == "outfall-worker.gguf"
    assert Path(out["gguf"]).read_bytes().startswith(b"GGUF")


def test_export_gguf_quantises_and_keeps_the_f16_path(tmp_path: Path) -> None:
    """Q4_K_M instead of 7.7GB of f16, with the binary's own libraries on the path."""
    work = tmp_path / "worker"
    (work / "merged").mkdir(parents=True)
    converter = tmp_path / "tools"
    converter.mkdir()
    _stub(
        converter / "convert_hf_to_gguf.py",
        "import sys\nargs = sys.argv[1:]\n"
        "open(args[args.index('--outfile') + 1], 'wb').write(b'GGUF' + b'\\0' * 32)\n",
    )
    quantize = _stub(
        converter / "llama-quantize",
        "import os, sys\n"
        "src, dst, kind = sys.argv[1], sys.argv[2], sys.argv[3]\n"
        "assert kind == 'Q4_K_M', kind\n"
        "assert os.environ.get('LD_LIBRARY_PATH') == os.path.dirname(os.path.abspath(__file__))\n"
        "open(dst, 'wb').write(b'GGUFq4' + b'\\0' * 16)\n",
    )

    out = worker_train.export_gguf(
        work,
        "local/model",
        converter_dir=converter,
        quantize="Q4_K_M",
        quantize_bin=quantize,
    )
    assert out["ok"] is True, out
    assert out["quantized"] == "Q4_K_M"
    assert Path(out["gguf"]).name == "outfall-worker-Q4_K_M.gguf"
    assert Path(out["f16"]).name == "outfall-worker.gguf"
    assert Path(out["f16"]).exists()


def test_the_merged_dir_is_described_the_way_the_converter_reads_it(tmp_path: Path) -> None:
    """Measured: at the end of a 21-minute run, `ValueError: Missing …/merged/tokenizer.model`.

    llama.cpp's phi3 converter takes the byte-level BPE path only when the merged
    directory's `tokenizer_config.json` names `GPT2Tokenizer`. `tok.save_pretrained()`
    writes the name of whatever class this transformers uses, and that is not a name the
    converter knows — so export copies the base model's own upstream description. A
    sentencepiece tokenizer is left alone: `tokenizer.model` is the converter's path.
    """
    base = tmp_path / "base"
    base.mkdir()
    (base / "tokenizer_config.json").write_text(
        json.dumps({"tokenizer_class": "GPT2Tokenizer"}), encoding="utf-8"
    )
    merged = tmp_path / "merged"
    merged.mkdir()
    (merged / "tokenizer.json").write_text("{}", encoding="utf-8")
    (merged / "tokenizer_config.json").write_text(
        json.dumps({"tokenizer_class": "TokenizersBackend"}), encoding="utf-8"
    )

    note = worker_train._make_merged_convertible(merged, str(base))
    assert note is not None and "GPT2Tokenizer" in note
    rewritten = json.loads((merged / "tokenizer_config.json").read_text(encoding="utf-8"))
    assert rewritten["tokenizer_class"] == "GPT2Tokenizer"

    # Already right: nothing to say, and nothing written.
    assert worker_train._make_merged_convertible(merged, str(base)) is None

    # Sentencepiece: leave the converter its own path.
    sp = tmp_path / "sp"
    sp.mkdir()
    (sp / "tokenizer.model").write_text("x", encoding="utf-8")
    (sp / "tokenizer_config.json").write_text(
        json.dumps({"tokenizer_class": "LlamaTokenizer"}), encoding="utf-8"
    )
    before = (sp / "tokenizer_config.json").read_text(encoding="utf-8")
    assert worker_train._make_merged_convertible(sp, str(base)) is None
    assert (sp / "tokenizer_config.json").read_text(encoding="utf-8") == before
