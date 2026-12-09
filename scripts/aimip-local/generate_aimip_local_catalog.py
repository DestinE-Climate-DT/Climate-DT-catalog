"""Generate the AQUA catalog of local aimip-claima output in DRS layout (e.g. on a workstation).

Same logic as scripts/aimip/generate_aimip_catalog.py (the AIMIP archive on Levante), whose functions are
reused: the sources are built from the inventory written by inventory_aimip_local.py, so that each source
points only to the current version of each file, and the members are selected with the ``realization``
parameter. The catalog has the same form as the ``aimip`` one, so the same Reader calls work on both.

The differences from Levante are:
- models and experiments are those found in the inventory, not a fixed list: the AQUA model is the
  ``<source_id>`` folder, the experiment the ``<experiment>`` folder;
- ocean tables (``Omon``, ``Oday``) give ``oce2d``/``oce3d`` sources;
- the AQUA grid is taken from the dimensions of the data (``lon-lat``, ``lon-lat-depth``);
- there are no reference datasets;
- the sources use the AQUA ``cmor-to-eccodes`` fixer (option ``--fixer``);
- the catalog folder also gets ``machine.yaml``, with the path of the DRS tree for any machine.

Usage:
    python inventory_aimip_local.py /path/to/aimip-drs aimip_local_inventory.json
    python generate_aimip_local_catalog.py aimip_local_inventory.json /path/to/aimip-local-catalog
    aqua add aimip-local -e /path/to/aimip-local-catalog
"""

import argparse
import datetime
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "aimip"))
from generate_aimip_catalog import XARRAY_KWARGS, date_range, dump, nested, patterns  # noqa: E402

# MIP table: frequency, realm and time chunk of the sources
TABLES = {
    "Amon": ("monthly", "atm", 12),
    "day": ("daily", "atm", 30),
    "Omon": ("monthly", "oce", 12),
    "Oday": ("daily", "oce", 30),
}
VERTICAL_DIMS = ("plev", "model_layer", "lev", "depth")
# AQUA grid of regular lat-lon data, by vertical dimension (other vertical dimensions: no regridding along them).
# Pressure levels use lon-lat-skipna: the variables of a source are often on different levels (e.g. ta at 850 hPa,
# zg at 500 hPa), so a level can be empty for one of them, and with lon-lat AQUA builds the regrid weights from
# such an empty level and masks the whole grid (all values NaN after regridding).
GRIDS = {None: "lon-lat", "plev": "lon-lat-skipna", "depth": "lon-lat-depth"}
# AQUA fixer of CMOR-like output: eccodes renames, plus sign changes and derived variables (tnlwrf = -rlut, z = zg * g...)
FIXER = "cmor-to-eccodes"
MARKER = ".aimip-local-catalog"  # written in the catalog folder: the script only overwrites its own output


def grid_name(dims):
    """Return the AQUA grid of a variable from its dimensions, False when AQUA cannot regrid it."""
    if not {"lat", "lon"} <= set(dims):
        return False
    vertical = next((d for d in dims if d in VERTICAL_DIMS), None)
    return GRIDS.get(vertical, "lon-lat")


def model_sources(inv, hdr, broken, base, exp, log, fixer=FIXER):
    """Return the AQUA sources of one experiment and the sorted list of its members."""
    groups = {}  # (table, grid label, kind): variables
    for key in inv:
        kbase, kexp, table, grid, var = key.split("|")
        if (kbase, kexp) != (base, exp):
            continue
        if table not in TABLES:
            log(f"  skip {table}/{var}: unknown table {table}")
            continue
        hkey = "|".join([base, table, grid, var])
        if hkey not in hdr:
            log(f"  skip {table}/{var}/{grid}: no readable file")
            continue
        dims = hdr[hkey]["dims"]
        kind = TABLES[table][1] + ("3d" if set(dims) & set(VERTICAL_DIMS) else "2d")
        groups.setdefault((table, grid, kind), []).append(var)

    sources, all_members = {}, set()
    for (table, grid, kind), variables in sorted(groups.items()):
        frequency, _, chunk = TABLES[table]
        # The regridded (gr) data are the default source when both grid labels are available
        native = grid == "gn" and (table, "gr", kind) in groups
        name = f"{frequency}-{kind}" + ("-native" if native else "")
        grids = {grid_name(hdr["|".join([base, table, grid, var])]["dims"]) for var in variables}
        if len(grids) > 1:
            log(f"  {name}: variables on different AQUA grids {sorted(grids, key=str)}, regridding disabled")
        members = sorted({m for var in variables for m in inv["|".join([base, exp, table, grid, var])]})
        all_members.update(members)
        urlpath = [
            p
            for var in sorted(variables)
            for p in patterns(base, exp, table, grid, var, inv["|".join([base, exp, table, grid, var])], broken)
        ]
        sources[name] = {
            "description": f"{frequency} {kind[3:].upper()} data on the {grid} grid ({', '.join(sorted(variables))})",
            "driver": "netcdf",
            "metadata": {
                "source_grid_name": grids.pop() if len(grids) == 1 else False,
                **({"fixer_name": fixer} if fixer else {}),
            },
            "args": {"urlpath": urlpath, "chunks": {"time": chunk}, "xarray_kwargs": dict(XARRAY_KWARGS)},
            "parameters": {
                "realization": {"description": "ensemble member", "type": "str", "default": members[0], "allowed": members}
            },
        }
        log(f"  {name}: {', '.join(sorted(variables))}")
    return sources, sorted(all_members)


def period(inv, base, exp):
    """Return the first and last date (YYYY-MM) of the files of one experiment."""
    dates = [
        date_range(f)
        for key, members in inv.items()
        if key.split("|")[:2] == [base, exp]
        for versions in members.values()
        for files in versions.values()
        for f in files
        if re.search(r"_\d+-\d+\.nc$", f)
    ]
    if not dates:
        return "?", "?"
    start, end = min(s for s, _ in dates), max(e for _, e in dates)
    return f"{start[:4]}-{start[4:6]}", f"{end[:4]}-{end[4:6]}"


def first_sentence(text, limit=120):
    """Return the first sentence of a text, shortened to limit characters."""
    sentence = re.split(r"(?<!\bal)(?<!\be\.g)[.;]\s", (text or "").strip(), maxsplit=1)[0].rstrip(".;")
    return sentence if len(sentence) <= limit else sentence[: limit - 3].rstrip() + "..."


def prepare(outdir):
    """Empty the catalog folder of a previous run of this script; refuse any other non-empty folder."""
    if os.path.isdir(outdir) and os.listdir(outdir):
        if not os.path.isfile(os.path.join(outdir, MARKER)):
            sys.exit(f"{outdir} is not empty and was not written by this script: choose another folder.")
        for name in ("catalog", "catalog.yaml", "machine.yaml"):
            target = os.path.join(outdir, name)
            if os.path.isdir(target):
                shutil.rmtree(target)
            elif os.path.exists(target):
                os.remove(target)
    os.makedirs(outdir, exist_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("inventory", help="JSON written by inventory_aimip_local.py")
    parser.add_argument("catalog", help="folder where the catalog is written")
    parser.add_argument("--root", help="path of the DRS tree on this machine (default: the one of the inventory)")
    parser.add_argument(
        "--aqua-data", help="folder for the AQUA grids, weights and areas (default: aqua-data inside the catalog folder)"
    )
    parser.add_argument("--fixer", default=FIXER, help=f"AQUA fixer of the sources (default: {FIXER}; 'none' for no fixer)")
    parser.add_argument("-q", "--quiet", action="store_true", help="do not list the sources")
    args = parser.parse_args(argv)
    log = (lambda msg: None) if args.quiet else print

    with open(args.inventory, encoding="utf-8") as stream:
        content = json.load(stream)
    inv, hdr, broken = content["inv"], content["hdr"], content["broken"]
    model_attrs, exp_attrs = content.get("models", {}), content.get("exps", {})
    outdir = os.path.abspath(args.catalog)
    root = os.path.abspath(args.root or content["root"])
    aqua_data = os.path.abspath(args.aqua_data or os.path.join(outdir, "aqua-data"))

    prepare(outdir)
    top = {}
    for base in sorted({k.split("|")[0] for k in inv}):
        model = base.split("/")[-1]
        if model in top:
            sys.exit(f"Two institutions have a model {model}: AQUA model names must be unique.")
        exps = {}
        for exp in sorted({k.split("|")[1] for k in inv if k.split("|")[0] == base}):
            log(f"{model} / {exp}")
            sources, members = model_sources(inv, hdr, broken, base, exp, log, None if args.fixer == "none" else args.fixer)
            if not sources:
                log("  no readable variable: experiment left out")
                continue
            dump({"sources": sources}, outdir, "catalog", model, f"{exp}.yaml")
            attrs = exp_attrs.get(f"{base}|{exp}", {})
            start, end = period(inv, base, exp)
            what = first_sentence(attrs.get("experiment")) or "aimip-claima run"
            description = f"{what}, {start} to {end}, {len(members)} member{'s' if len(members) > 1 else ''}"
            exps[exp] = nested(description, f"{{{{CATALOG_DIR}}}}/{exp}.yaml")
        if not exps:
            continue
        dump({"sources": exps}, outdir, "catalog", model, "main.yaml")
        attrs = model_attrs.get(base, {})
        description = first_sentence(attrs.get("source")) or model
        if attrs.get("institution_id") and attrs["institution_id"] not in description:
            description += f", {attrs['institution_id']}"
        top[model] = nested(description, f"{{{{CATALOG_DIR}}}}/catalog/{model}/main.yaml")
    if not top:
        sys.exit("No readable variable in the inventory.")

    parameters = {"AIMIP_PATH": {"type": "str", "description": "the local aimip-claima DRS tree", "default": root}}
    dump({"metadata": {"parameters": parameters}, "sources": top}, outdir, "catalog.yaml")
    paths = {kind: os.path.join(aqua_data, kind) for kind in ("grids", "weights", "areas")}
    for path in paths.values():
        os.makedirs(path, exist_ok=True)
    dump({"default": {"paths": paths, "intake": {"AIMIP_PATH": root}}}, outdir, "machine.yaml")
    with open(os.path.join(outdir, MARKER), "w", encoding="utf-8") as stream:
        stream.write(f"generated on {datetime.datetime.now().isoformat(timespec='seconds')} from {root}\n")
    print(f"Catalog with {len(top)} model{'s' if len(top) > 1 else ''} written to {outdir}")


if __name__ == "__main__":
    main()
