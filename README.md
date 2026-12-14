# CAMELS-SPAT-SA

[CAMELS-SPAT-SA](https://github.com/IngriPetry/camels_spat_sa) adapts the
CAMELS-SPAT processing workflow for South America. This repository is a **fork
of [CAMELS-SPAT](https://github.com/CH-Earth/camels_spat)** and retains the
original project's code and commit history.

Current development focuses on discharge data. Other processing stages retain
the original North America workflows and require adaptation before use in
South America.

The original CAMELS-SPAT dataset (Catchment Attributes and MEteorology for
Large-Sample studies - SPATially distributed) and its methods are described in
the [original publication](https://egusphere.copernicus.org/preprints/2025/egusphere-2025-893/).
The [original published data](https://dx.doi.org/10.20383/103.01216) belong to that
project; South America discharge processing is documented below.

## South America discharge adaptation

The South America discharge readers, curation rules, saved decisions, and
regression fixtures are maintained in [6_flow_data/south_america](6_flow_data/south_america/README.md).
They build the South America discharge collection from original local provider
data and bundled supporting inputs; downloading observations is a separate step.
Use `python 6_flow_data/run_south_america.py check` for preflight and see that
guide for rebuilding, tests, data paths, and metadata generation. Generated
observations stay outside the code repository under `../processing_data/`.

## Issues and questions

Report problems or ask questions about this South America adaptation in the
[CAMELS-SPAT-SA issue tracker](https://github.com/IngriPetry/camels_spat_sa/issues).

## Repository description

This repository contains the following sub-folders:

- **0_config** - contains a configuration file with all high-level decisions. Prevents needing to hard-code paths in the remainder of the code and this in turns leads to more efficient reproducibility.
- **1_Python_setup** - contains: compiled `fiona` and `gdal` libraries for Windows 64-bit, Python package requirements and code to configure a Python virtual environment.
- **2_reference_shapefiles** - contains the original North America code to obtain and process reference shapefiles from the CAMELS-US and Water Survey of Canada data sets.
- **3_merit_hydro** - contains code to obtain MERIT Hydro flow accumulation and flow direction grids, and MERIT Hydro-derived shapefiles.
- **4_data_structure_prep** - contains South America discharge metadata preparation alongside the original North America metadata and folder setup scripts.
- **5_basin_delineation** - contains code to subset downloaded MERIT Hydro-derived shapefiles to the basins of interest, and ensure that the shapefile extent aligns with the USGS and RHBN gauge locations.
- **6_flow_data** - contains South America discharge curation, release validation and station observation setup under `south_america/`, alongside the original USGS and Water Survey of Canada download and processing scripts.
- **7_forcing_data** - contains code to obtain and process four forcing data sets: ERA5, EM-Earth, RDRS, and Daymet.
- **8_geospatial_data** - contains code to obtain and process 12 geospatial data sets, covering: climate (WorldClim), topography (MERIT Hydro), land cover (GLCLU2019 land cover and forest height, MODIS land cover and LAI, LGRIP30) surface water (HydroLAKES), soil (Pelletier, SOILGRIDS), geology (GLHYMPS).
- **9_attributes** - contains code to calculate basin attributes from the streamflow, forcing and geospatial data, at lumped and sub-basin resolutions.
- **10_analysis** - contains code for paper plots and various checks.
- **11_updates** - contains code for data set updates after initial publication.
