# Shared setup: packages, publication theme, palette, paths.
#
# Dependency mechanism: this pipeline uses the packages installed with the
# system R (4.6.0). renv is deliberately not bootstrapped here because it
# would rebuild the heavy sf stack into a project library; setup.R records
# the exact package versions in the report instead, and lme4 is optional
# (mixed models are only run when it is available).
required <- c("ggplot2", "dplyr", "tidyr", "readr", "sf", "patchwork",
              "scales", "broom", "MASS")
missing <- required[!vapply(required, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing)) stop("Missing R packages: ", paste(missing, collapse = ", "))

suppressPackageStartupMessages({
  library(ggplot2); library(dplyr); library(tidyr); library(readr)
  library(sf); library(patchwork); library(scales)
})

# Paths: analysis/R/setup.R -> analysis/ -> repo root -> outputs/analysis/<latest>
R_DIR <- tryCatch({
  of <- sys.frame(1)$ofile
  if (!is.null(of)) dirname(normalizePath(of)) else getwd()
}, error = function(e) getwd())
ANALYSIS_DIR <- if (basename(R_DIR) == "R") dirname(R_DIR) else R_DIR
EXPORT_ROOT <- Sys.getenv("KAPAN_ANALYSIS_DIR", unset = "")
if (!nzchar(EXPORT_ROOT)) {
  root <- file.path(ANALYSIS_DIR, "..", "outputs", "analysis")
  dirs <- list.dirs(root, full.names = TRUE, recursive = FALSE)
  if (!length(dirs)) stop("No analysis export found; run scripts/export_analysis.py first.")
  EXPORT_ROOT <- dirs[which.max(file.info(dirs)$mtime)]
}
EXPORT_ROOT <- normalizePath(EXPORT_ROOT)
OUT_DIR <- file.path(ANALYSIS_DIR, "outputs")
FIG_DIR <- file.path(OUT_DIR, "figures")
TAB_DIR <- file.path(OUT_DIR, "tables")
REP_DIR <- file.path(OUT_DIR, "reports")
for (d in c(FIG_DIR, TAB_DIR, REP_DIR)) dir.create(d, showWarnings = FALSE, recursive = TRUE)

# Okabe-Ito: colourblind-safe.
OKABE <- c("#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#F0E442", "#000000")
profile_cols <- c(P0_male = "#0072B2", P1_female = "#009E73", P2_child = "#E69F00",
                  P3_elderly = "#D55E00", P4_pwd = "#CC79A7", P5_sexual_minority = "#56B4E9")

# Every figure says what its numbers are. No simulated value is ever
# presented as observed pedestrian behaviour.
caption_sim <- function() paste(
  "Simulated output - synthetic demand and expert-derived priors,",
  "not observed pedestrian behaviour."
)

theme_kapan <- function(base_size = 11) {
  theme_minimal(base_size = base_size) +
    theme(
      panel.grid.minor = element_blank(),
      panel.grid.major = element_line(colour = "grey92", linewidth = 0.3),
      axis.title = element_text(colour = "grey20"),
      plot.title = element_text(face = "bold", size = base_size + 1),
      plot.subtitle = element_text(colour = "grey35"),
      plot.caption = element_text(colour = "grey45", hjust = 0, size = base_size - 2),
      legend.position = "bottom",
      strip.text = element_text(face = "bold")
    )
}
theme_set(theme_kapan())

save_fig <- function(plot, name, width = 7, height = 4.5) {
  ggsave(file.path(FIG_DIR, paste0(name, ".png")), plot,
         width = width, height = height, dpi = 300, bg = "white")
  ggsave(file.path(FIG_DIR, paste0(name, ".pdf")), plot,
         width = width, height = height, bg = "white")
  invisible(plot)
}

write_table <- function(frame, name) {
  readr::write_csv(frame, file.path(TAB_DIR, paste0(name, ".csv")))
  invisible(frame)
}
