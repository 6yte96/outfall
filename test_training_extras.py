import subprocess
import sys

# Test if torch is installed
try:
    import torch
    print("Torch is installed:", torch.__version__)
except ImportError as e:
    print("ERROR: Torch is not installed:", e)
    print("\nTo install training extras, run:")
    print("  pip install 'outfall[train]'")
    print("  # or, from a checkout:")
    print("  uv pip install torch transformers peft datasets")
    sys.exit(1)

# Test if transformers is installed
try:
    import transformers
    print("Transformers is installed:", transformers.__version__)
except ImportError as e:
    print("ERROR: Transformers is not installed:", e)
    sys.exit(1)

# Test if peft is installed
try:
    import peft
    print("PEFT is installed:", peft.__version__)
except ImportError as e:
    print("ERROR: PEFT is not installed:", e)
    sys.exit(1)

# Test if datasets is installed
try:
    import datasets
    print("Datasets is installed:", datasets.__version__)
except ImportError as e:
    print("ERROR: Datasets is not installed:", e)
    sys.exit(1)

print("\nAll training dependencies are installed.")
