"""Inventory of local aimip-claima output in DRS layout, input of generate_aimip_local_catalog.py.

Same logic as scripts/aimip/inventory_aimip.py (the AIMIP archive on Levante), whose functions are reused.
The tree below root is the one of the AIMIP archive, written by the aimip-claima converter:

    <institution>/<source_id>/<experiment>/<member>/<table>/<variable>/<grid_label>[/<version>]/
        <variable>_<table>_<source_id>_<experiment>_<member>_<grid_label>_<start>-<end>.nc

The differences from Levante are:
- the model folders are all the folders directly below root, not a fixed list;
- the dimensions of each variable are read from any experiment, not only from ``aimip``;
- the inventory also keeps a few global attributes of each model and experiment, used for the descriptions.

Usage (any python with xarray and netCDF4, e.g. the AQUA environment):
    python inventory_aimip_local.py /path/to/aimip-drs aimip_local_inventory.json
"""

import json
import os
import sys

import xarray as xr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "aimip"))
import inventory_aimip as levante  # noqa: E402

# Global attributes kept for the descriptions of models and experiments
MODEL_ATTRS = ("source_id", "institution_id", "source")
EXP_ATTRS = ("experiment_id", "experiment", "aimip_run")


def model_folders(root):
    """Return the folders directly below root (the institutions)."""
    return sorted(d for d in os.listdir(root) if not d.startswith(".") and os.path.isdir(os.path.join(root, d)))


def sample_file(root, key, members, broken):
    """Return a readable file of one variable (newest version of the first member), or None."""
    base, exp, table, grid, var = key.split("|")
    for member in sorted(members):
        version = sorted(members[member])[-1]
        folder = [base, exp, member, table, var, grid] + ([version] if version != "-" else [])
        for filename in members[member][version]:
            if "/".join([*folder, filename]) not in broken and f"_{grid}_" in filename:
                return os.path.join(root, *folder, filename)
    return None


def headers(root, inv, broken):
    """Return the dimensions of each variable and the global attributes of each model and experiment."""
    hdr, models, exps = {}, {}, {}
    for key, members in sorted(inv.items()):
        base, exp, table, grid, var = key.split("|")
        hkey = "|".join([base, table, grid, var])
        if hkey in hdr and f"{base}|{exp}" in exps:
            continue
        path = sample_file(root, key, members, broken)
        if path is None:
            continue
        with xr.open_dataset(path, decode_times=False) as ds:
            hdr.setdefault(hkey, {"dims": list(ds[var].dims), "sizes": dict(ds.sizes)})
            models.setdefault(base, {k: str(ds.attrs[k]) for k in MODEL_ATTRS if k in ds.attrs})
            exps.setdefault(f"{base}|{exp}", {k: str(ds.attrs[k]) for k in EXP_ATTRS if k in ds.attrs})
    return hdr, models, exps


def main(root, output):
    levante.MODEL_FOLDERS = model_folders(root)
    inv = levante.scan(root)
    if not inv:
        sys.exit(f"No netCDF file in DRS layout found below {root}.")
    broken = levante.broken_files(root, inv)
    hdr, models, exps = headers(root, inv, broken)
    with open(output, "w", encoding="utf-8") as out:
        json.dump({"root": os.path.abspath(root), "inv": inv, "hdr": hdr, "broken": broken, "models": models, "exps": exps}, out)
    print(f"{len(inv)} variables, {len(broken)} unreadable files: inventory written to {output}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
