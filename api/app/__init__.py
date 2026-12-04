"""EDAgent API package."""

import os

# The free server has a tenth of one CPU, so extra maths threads gain nothing, and each OpenBLAS thread reserves
# tens of megabytes: with the default (one per core) an idle process on a 12-core machine committed 497 MB, with
# one thread 126 MB. This must run before NumPy is first imported; a value already set by the host wins.
for _variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_variable, "1")
