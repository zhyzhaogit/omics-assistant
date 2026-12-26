import json
import platform
import sys

packages = {
    name: sys.modules[name].__version__
    for name in ("pandas", "numpy", "matplotlib", "lifelines", "rdkit", "scipy")
    if name in sys.modules and hasattr(sys.modules[name], "__version__")
}
print("OMICS_VERSIONS=" + json.dumps({"python": platform.python_version(), "packages": packages}))
