"""
Sectoral labor share pipeline (1947-2025).
Source: BEA GDP-by-Industry accounts.
LS = compensation of employees / current-dollar value added.
Place the BEA bulk files in data/ and run from the repo root.
"""
import pandas as pd
import numpy as np
import os

# ------------------------------------------------------------
# SIC segment (1947-1996): two classification blocks (1972-SIC
# 1947-1987, 1987-SIC 1987-1997) in one workbook. Header on row 0,
# col 0 = series tag ("VA"/"COMP"), col 1 = title whose leading
# spaces encode the hierarchy (major divisions at indent 6).
# ------------------------------------------------------------
SIC_FILE    = "data/ValueAddedAnnualeDal47.xls"
SIC_VA_72   = "72SIC_VA, GO, II"
SIC_COMP_72 = "72SIC_Components of VA"
SIC_VA_87   = "87SIC_VA, GO, II"
SIC_COMP_87 = "87SIC_Components of VA"

def load_bea_sic(path, sheet, series, tag):
    df = pd.read_excel(path, sheet_name=sheet, header=0)
    df = df.rename(columns={df.columns[0]: "series_tag",
                            df.columns[1]: "industry_name"})
    df = df[df["series_tag"].astype(str).str.strip() == tag]
    year_cols = [c for c in df.columns
                 if isinstance(c, (int, float)) and not pd.isna(c)]
    df_long = df.melt(id_vars=["series_tag", "industry_name"],
                      value_vars=year_cols, var_name="year", value_name=series)
    df_long["year"] = df_long["year"].astype(int)
    df_long[series] = pd.to_numeric(df_long[series], errors="coerce")
    # hierarchy level from leading spaces; clean titles of footnotes /1/
    df_long["indent"] = (df_long["industry_name"].str.len()
                         - df_long["industry_name"].str.lstrip().str.len())
    df_long["industry_clean"] = (df_long["industry_name"].str.lstrip()
                                 .str.replace(r"\s*/\d+/$", "", regex=True)
                                 .str.strip())
    return df_long

# load the four sheets with their tags
va_72   = load_bea_sic(SIC_FILE, SIC_VA_72,   "va",   "VA")
comp_72 = load_bea_sic(SIC_FILE, SIC_COMP_72, "comp", "COMP")
va_87   = load_bea_sic(SIC_FILE, SIC_VA_87,   "va",   "VA")
comp_87 = load_bea_sic(SIC_FILE, SIC_COMP_87, "comp", "COMP")

# merge VA and compensation on cleaned title + year
sic72 = va_72.merge(comp_72, on=["industry_clean", "year"],
                    how="outer", suffixes=("_va", "_comp"))
sic87 = va_87.merge(comp_87, on=["industry_clean", "year"],
                    how="outer", suffixes=("_va", "_comp"))

# keep major SIC divisions (indent 6), exclude government components
sic72 = sic72[(sic72["indent_va"] == 6) &
              (~sic72["industry_clean"].isin(["Federal", "State and local"]))].copy()
sic87 = sic87[(sic87["indent_va"] == 6) &
              (~sic87["industry_clean"].isin(["Federal", "State and local"]))].copy()

# labor share: scale-invariant ratio (millions here, billions in NAICS)
for df in (sic72, sic87):
    df["LS"] = np.where(df["va"] > 0, df["comp"] / df["va"], np.nan)
    df["sic_basis"] = "sic72" if df is sic72 else "sic87"

sic_panel = pd.concat([sic72, sic87], ignore_index=True)
# resolve the 1987 overlap in favor of the later (87SIC) vintage
sic_panel = sic_panel[~((sic_panel["sic_basis"] == "sic72") &
                        (sic_panel["year"] == 1987))]
# period dummies flag the harmonization discontinuities
sic_panel["d_pre1987"] = (sic_panel["year"] < 1987).astype(int)
sic_panel["d_1987_96"] = sic_panel["year"].between(1987, 1996).astype(int)

os.makedirs("data/processed", exist_ok=True)
sic_panel.to_csv("data/processed/labor_share_sic_panel.csv", index=False)
print("SIC panel:", sic_panel.shape,
      sic_panel["year"].min(), "-", sic_panel["year"].max())

# ------------------------------------------------------------
# NAICS segment (1997-2025): two workbooks. Header at row 5,
# year columns are STRINGS, hierarchy by indentation (the 15
# private 2-digit sectors at indent 4). In the Components file each
# sector spans 3 rows (compensation, taxes, GOS) nested under the
# sector header: associate compensation to its parent via ffill,
# keep only direct children (indent 8), dedup keeping the largest
# value per sector-year. Merge on names, never on line numbers.
# ------------------------------------------------------------
NAICS_VA_FILE   = "data/ValueAddedAnnualedal97.xlsx"
NAICS_COMP_FILE = "data/ComponentsValueAddeddal97.xlsx"

def load_bea_naics(path, series):
    df = pd.read_excel(path, sheet_name=0, header=5)
    df = df[df["Line"].astype(str).str.strip() != "Line"]
    df = df.rename(columns={df.columns[0]: "line",
                            df.columns[1]: "industry_name"})
    # year columns are strings of digits here (unlike the SIC file)
    year_cols = [c for c in df.columns if str(c).strip().isdigit()]
    df_long = df.melt(id_vars=["line", "industry_name"],
                      value_vars=year_cols, var_name="year", value_name=series)
    df_long["year"] = df_long["year"].astype(int)
    df_long[series] = pd.to_numeric(df_long[series], errors="coerce")
    df_long["indent"] = (df_long["industry_name"].str.len()
                         - df_long["industry_name"].str.lstrip().str.len())
    df_long["industry_clean"] = (df_long["industry_name"].str.lstrip()
                                 .str.replace(r"\s*/\d+/$", "", regex=True)
                                 .str.strip())
    return df_long

va_naics = load_bea_naics(NAICS_VA_FILE, "va")
comp_raw = load_bea_naics(NAICS_COMP_FILE, "comp")

# sort by NUMERIC line: "line" is a string, a naive sort is
# lexicographic ("10" < "2") and corrupts the parent assignment
comp_raw["line_num"] = pd.to_numeric(comp_raw["line"], errors="coerce")
comp_raw = comp_raw.sort_values(["line_num", "year"]).reset_index(drop=True)

# parent sector = last indent-4 header seen, in sheet order
comp_raw["parent"] = comp_raw["industry_clean"].where(comp_raw["indent"] == 4)
comp_raw["parent"] = comp_raw["parent"].ffill()

# compensation rows directly under a sector header (indent 8)
comp_naics = comp_raw[(comp_raw["industry_clean"] == "Compensation of employees") &
                      (comp_raw["indent"] == 8)].copy()
comp_naics = comp_naics.dropna(subset=["parent"])
comp_naics = comp_naics[~comp_naics["parent"].isin(
    ["Gross domestic product", "Private industries", "Addenda:"])]
# sector-level row dominates sub-components: keep the largest per sector-year
comp_naics = (comp_naics.sort_values("comp", ascending=False)
              .drop_duplicates(subset=["parent", "year"], keep="first"))

va_naics_j = va_naics[va_naics["indent"] == 4].copy()
naics_panel = va_naics_j.merge(comp_naics[["parent", "year", "comp"]],
                               left_on=["industry_clean", "year"],
                               right_on=["parent", "year"], how="outer")

# exclude government, build LS
naics_panel = naics_panel[~naics_panel["industry_clean"].isin(
    ["Federal", "State and local"])].copy()
naics_panel["LS"] = np.where(naics_panel["va"] > 0,
                             naics_panel["comp"] / naics_panel["va"], np.nan)

# map NAICS sectors onto the 9 SIC divisions (approximations documented:
# Transport+Utilities+Information -> TPU; four service sectors -> Services)
sic_div_map = {
    "Agriculture, forestry, fishing, and hunting": "Agriculture, forestry, and fishing",
    "Mining": "Mining",
    "Construction": "Construction",
    "Manufacturing": "Manufacturing",
    "Wholesale trade": "Wholesale trade",
    "Retail trade": "Retail trade",
    "Transportation and warehousing": "Transportation and public utilities",
    "Utilities": "Transportation and public utilities",
    "Information": "Transportation and public utilities",  # approximate
    "Finance, insurance, real estate, rental, and leasing": "Finance, insurance, and real estate",
    "Professional and business services": "Services",
    "Educational services, health care, and social assistance": "Services",
    "Arts, entertainment, recreation, accommodation, and food services": "Services",
    "Other services, except government": "Services",
}
naics_panel["sector_sic"] = naics_panel["industry_clean"].map(sic_div_map)

# ------------------------------------------------------------
# Junction: concatenate the two segments, flag provenance
# ------------------------------------------------------------
sic_panel["source"] = "sic_reconstructed"
naics_panel["source"] = "naics_native"
naics_panel["d_pre1987"] = 0
naics_panel["d_1987_96"] = 0
sic_panel["industry_sic"] = sic_panel["industry_clean"]
naics_panel["industry_sic"] = naics_panel["sector_sic"]
naics_panel["industry_clean"] = naics_panel["industry_clean"]

common_cols = ["industry_sic", "industry_clean", "year", "LS",
               "d_pre1987", "d_1987_96", "source"]
panel_full = pd.concat([sic_panel[common_cols], naics_panel[common_cols]],
                       ignore_index=True)

# junction check: 1997 LS by source
check = panel_full[panel_full["year"] == 1997]
print(check.groupby(["industry_sic", "source"])["LS"].mean().unstack())

panel_full.to_csv("data/processed/labor_share_panel_full.csv", index=False)
print("Full panel:", panel_full.shape,
      panel_full["year"].min(), "-", panel_full["year"].max(),
      "| sectors:", panel_full["industry_sic"].nunique())
