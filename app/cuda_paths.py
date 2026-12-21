from __future__ import annotations

import glob
import os
import sys


def add_cuda_dll_dirs() -> list[str]:
    if sys.platform != "win32":
        return []
    added: list[str] = []
    search_roots = [p for p in sys.path if p.endswith("site-packages")]
    venv_site = os.path.join(sys.prefix, "Lib", "site-packages")
    if venv_site not in search_roots:
        search_roots.append(venv_site)
    for site_packages in search_roots:
        for dll_dir in glob.glob(os.path.join(site_packages, "nvidia", "*", "bin")):
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(dll_dir)
            os.environ["PATH"] = dll_dir + os.pathsep + os.environ.get("PATH", "")
            added.append(dll_dir)
    return added
