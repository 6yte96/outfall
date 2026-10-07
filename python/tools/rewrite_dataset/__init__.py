"""Worker-identity dataset: shaping *who the worker is*, not a scrubbing filter.

The worker runs on the user's machine and decides whether to answer locally or
delegate to a stronger model. When it delegates, it hands over a description of
the *problem*, never a description of the *machine* — because that line is read
by a model outside.

That behaviour is trained, not bolted on. This package builds the data:

    seeds.py       scenarios: a real request, the local answer, the delegated form
    injectors.py   machine-context vocabulary, for generating scenario variants
    build.py       emits train / held-out JSONL and checks every label's invariants
    evaluate.py    scores a model without a GPU, against the invariants
    train_config.py LoRA recipe and system prompt for a rented GPU

The deterministic gate in `privacy/` stays as a floor. It is a seatbelt, not the
mechanism: the floor catches credentials the model missed, and nothing more.
"""

__all__: list[str] = []
