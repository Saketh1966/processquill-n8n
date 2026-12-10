"""ProcessQuill — Intelligent Process Mining & Validated n8n Workflow Synthesis."""

import os

# Guard OpenBLAS thread pool allocation on multi-core Windows hosts before numpy/scipy/cvxopt load.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

__version__ = "0.1.0"
