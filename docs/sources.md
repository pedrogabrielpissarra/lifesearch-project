# Bibliography and Data Sources

This section documents the main data sources and scientific publications that were consulted and used as a basis for the development of the LifeSearch application and for obtaining exoplanet data.

## Exoplanet Catalogs and Databases

*   **[Habitable Worlds Catalog (HWC) - PHL](https://phl.upr.edu/hwc)**
    *   A catalog of potentially habitable exoplanets maintained by the Planetary Habitability Laboratory (PHL) at the University of Puerto Rico at Arecibo. Frequently referenced in development for data and classifications.

*   **[NASA Exoplanet Archive](https://exoplanetarchive.ipac.caltech.edu/)**
    *   An online astronomical database and data service that collects and serves public data on exoplanets and their host stars. Primary data source for the LifeSearch application.

*   **[ExoAtmospheres Database (IAC)](https://research.iac.es/proyecto/muscat/exoatm/table)**
    *   Community database of exoplanet atmospheric observations maintained by the Instituto de Astrofísica de Canarias, with molecular detections (H2O, CH4, CO2, CO, NH3, DMS, etc.) and publication references per planet. A snapshot of its public CSV export is cached in the repo as `lifesearch/data/exoatmospheres.csv` and feeds the measured factors of the Astrobiology Index (ABI). Coverage is small (about 140 planets with atmospheric observations): no recorded detection means no data, never a zero score.

*   **[The Habitable Zone Gallery (HZGallery)](http://www.hzgallery.org/)**
    *   A website that provides information and visualizations about the habitable zones of stars with confirmed exoplanets. Used as a source for habitable zone parameters.

*   **[ESEP Exoplanet Catalog (Observatoire de Paris)](http://exoplanetes.esep.pro/index.php/home-fr/table-des-exoplanetes-fr)**
    *   An interactive catalog of exoplanets maintained by the Observatoire de Paris.

*   **[NASA Science - Exoplanet Catalog](https://science.nasa.gov/exoplanets/exoplanet-catalog/)**
    *   NASA portal with information and a catalog of exoplanets for the public and researchers.

## Scientific Publications and Methodologies

*   **[A new representation of stellar habitable zones (Kopparapu et al., 2013, 2014) - Referenced in MNRAS Article](https://academic.oup.com/mnras/article/471/4/4628/4096396)**
    *   This Monthly Notices of the Royal Astronomical Society (MNRAS) article (Hill et al., 2017) likely references or uses habitable zone models such as those by Kopparapu et al. to catalog exoplanets and their habitable zones. The specific link points to "Catalogue of habitable zone exoplanets" by M. L. Hill, C. A. L. Bailer-Jones, J. L. Benson, D. S. P. Teixeira.

*   **[Standard Primary Habitability (SPH) - PHL](https://phl.upr.edu/projects/standard-primary-habitability-sph)**
    *   A metric developed by the Planetary Habitability Laboratory to quantify the habitability of an exoplanet based on primary conditions for life as we know it.

## How the sources are merged (fallback order)

`merge_data_sources` in `lifesearch/data.py` combines four layers, in this priority order:

1. **NASA Exoplanet Archive** (TAP, `pscomppars` table, 24 h cache) — primary source; its values win.
2. **Habitable Worlds Catalog** (`lifesearch/data/hwc.csv`, 5,599 planets) — fills fields missing from NASA: mass, radius, period, semi-major axis, eccentricity, stellar age, plus the HWC ESI kept separately as `pl_esi_hwc`. Equilibrium temperature comes from the HWC column **`P_TEMP_EQUIL`, which is already in Kelvin** (e.g. Kepler-22 b = 243.87 K, LHS 1140 b = 205.64 K), so it maps directly to `pl_eqt` with no unit conversion. The surface-temperature column `P_TEMP_SURF` is available in the CSV but is not currently mapped.
3. **HZGallery** (`lifesearch/data/table-hzgallery.csv`, 5,100 planets) — habitable-zone limits and reference equilibrium temperature.
4. **ExoAtmospheres** (`lifesearch/data/exoatmospheres.csv`, snapshot of the IAC public CSV export) — measured molecular detections used only by the Astrobiology Index: Life Compounds (CHNOPS carriers detected) and Chemical Disequilibrium (CH4 + CO2 as a potential biosignature pair), each shown with its publication reference and a "measured" badge.

Planets are matched across sources by normalized name (spacing/case-insensitive), so "Kepler-22 b" matches in all sources.

Known limitation: the fallback completes missing fields but does not replace the primary source — if the NASA archive returns no row for a planet, that planet is skipped in `/results` even if it exists in the HWC (this is why Earth and Jupiter do not enter through search).
