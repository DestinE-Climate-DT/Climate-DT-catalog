# aimip-local catalog

Scripts that write an AQUA catalog of the output of [aimip-claima](https://github.com/CLAIMA-EU/aimip-claima)
runs made on your own machine. They follow the same logic as the scripts of the [`aimip`](../../catalogs/aimip)
catalog of the AIMIP archive on Levante ([`../aimip/`](../aimip/)), and reuse their functions:

1. `inventory_aimip_local.py` walks a DRS tree and writes a JSON inventory: the files of each variable for each
   member and version, the dimensions of each variable, the unreadable files.
2. `generate_aimip_local_catalog.py` builds the catalog from the inventory. Each source points only to the
   current version of each file, unreadable files are left out, and members are selected with the `realization`
   parameter.

So the local catalog has the same form as the Levante one (`monthly-atm2d`, `monthly-atm3d`, ..., `realization`,
`AIMIP_PATH`), and the same `Reader` calls work on both.

The catalog holds absolute paths of your machine, so it is not stored in this repository: each user generates it
in a folder of their own.

## Input: the DRS tree

The scripts read the tree written by the aimip-claima converter, with the layout of the AIMIP archive:

```
<root>/<institution>/<source_id>/<experiment>/<member>/<table>/<variable>/<grid_label>[/<version>]/
    <variable>_<table>_<source_id>_<experiment>_<member>_<grid_label>_<start>-<end>.nc
```

- one variable per file, with CMOR name and `units`, on a CF time axis; no `sample` dimension;
- `<member>` is the variant label `r<N>i1p1f1` (single-digit `N` if some files of a member must be left out);
- `<table>` is `Amon`, `day`, `Omon` or `Oday`; `<version>` is `vYYYYMMDD` (optional);
- `<start>-<end>` as `YYYYMM` or `YYYYMMDD`; versions with overlapping periods: the newest wins;
- global attributes `source` and `institution_id` give the model description, `experiment` the experiment one.

The raw files written by `aimip run` (`monthly_mean_predictions.nc`, ...) are **not** read: they must be converted
first.

## Usage

With a python environment that has `xarray`, `netCDF4` and `pyyaml` (e.g. the AQUA environment):

```bash
python scripts/aimip-local/inventory_aimip_local.py /path/to/aimip-drs aimip_local_inventory.json
python scripts/aimip-local/generate_aimip_local_catalog.py aimip_local_inventory.json ~/aimip-local-catalog
aqua add aimip-local -e ~/aimip-local-catalog
```

Run both scripts again after new runs are converted: the generator rewrites the catalog it wrote before (it refuses
to write into any other non-empty folder). With `aqua add -e` the catalog is linked, so it does not need to be
added again.

Options of the generator:

- `--root DIR`: path of the DRS tree on this machine (default: the one stored in the inventory);
- `--aqua-data DIR`: where AQUA writes grids, weights and areas (default: `aqua-data` in the catalog folder);
- `--fixer NAME`: AQUA fixer of every source (default `cmor-to-eccodes`, `none` for no fixer);
- `-q`: do not list the sources.

The DRS tree is the default of the `AIMIP_PATH` parameter, in `catalog.yaml` and in `machine.yaml`. The
`machine.yaml` has a single `default` entry, used on any machine.

## Catalog

| AQUA level | from | example |
|------------|------|---------|
| model | `<source_id>` | `DLESyM-v1-1` |
| exp | `<experiment>` | `aimip`, or the name of a test run |
| source | table, 2D or 3D, grid label | `monthly-atm2d`, `monthly-atm3d`, `monthly-oce2d`, `monthly-oce3d`, `daily-atm2d` |

As on Levante, a variable is 3D when it has a vertical dimension (`plev`, `model_layer`, `lev`, `depth`), and when
both `gn` and `gr` data exist the `gr` ones are the default and the `gn` ones get the `-native` suffix.

```python
from aqua import Reader
reader = Reader(catalog="aimip-local", model="DLESyM-v1-1", exp="aimip", source="monthly-atm2d", realization="r2i1p1f1")
data = reader.retrieve(var="2t")
```

Differences from the Levante scripts:

- models and experiments are the ones found in the tree, not a fixed list;
- ocean tables give `oce2d`/`oce3d` sources;
- the AQUA grid comes from the dimensions of the data: `lon-lat`, or `lon-lat-depth` with a `depth` dimension;
- the sources use the AQUA `cmor-to-eccodes` fixer (see below);
- no reference datasets (ERA5, GPCP);
- the generator also writes `machine.yaml`.

## Things to know

- **Fixer**: the sources use `cmor-to-eccodes`, which AQUA provides for CMOR-like output; no new fixer is needed.
  The eccodes convention renames the CMOR names (`tas` to `2t`, `psl` to `msl`, `pr` to `tprate`, `tos`...) and
  converts units when the files have `units`; `cmor-to-eccodes` adds what a rename cannot do: `tnlwrf = -rlut`,
  `tnswrf = rsdt - rsut`, `snswrf`, `snlwrf`, `slhtf = -hfls`, `ishf = -hfss`, `ie = -evspsbl`, `z = zg * g`.
  The CMOR variable is kept next to the derived one (e.g. both `zg` and `z`). When `z` is read, AQUA logs
  `Requested derived variable z cannot be computed` although `z` comes out right: not investigated yet.
- **3-D ocean fields are not regridded** with the AQUA grid definitions up to aqua-core 1.2.4: `lon-lat-depth` has
  no `path` (AQUA logs `Regridder for vertical coordinate depth not found`); a definition with
  `path: {depth: data}` works. Areas, field means and 2-D regridding work.
- AQUA needs CDO ≥ 2.6.2 for areas and regridding: use the CDO of the AQUA conda environment.
