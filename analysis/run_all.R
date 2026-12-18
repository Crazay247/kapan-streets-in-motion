# Entry point: Rscript analysis/run_all.R
#
# Reads the newest export under outputs/analysis/ (or KAPAN_ANALYSIS_DIR),
# runs every module and writes figures, tables and the report under
# analysis/outputs/. The website never runs this: R is a local research tool.

args <- commandArgs(trailingOnly = FALSE)
file_arg <- grep("^--file=", args, value = TRUE)
BASE <- if (length(file_arg)) dirname(normalizePath(sub("^--file=", "", file_arg))) else getwd()

source(file.path(BASE, "R", "setup.R"))
for (f in c("import_data.R", "movement_analysis.R", "morphology_analysis.R",
            "behavioural_analysis.R", "scenario_comparison.R",
            "uncertainty_analysis.R", "spatial_analysis.R",
            "criteria_analysis.R", "generate_report.R")) {
  source(file.path(BASE, "R", f))
}

k <- read_export()
message("export: ", EXPORT_ROOT, " (", nrow(k$trips), " trips, ", nrow(k$runs), " runs)")

results <- list(
  movement    = movement_analysis(k),
  morphology  = morphology_analysis(k),
  behaviour   = behavioural_analysis(k),
  scenario    = scenario_comparison(k),
  uncertainty = uncertainty_analysis(k),
  spatial     = spatial_analysis(k),
  criteria    = criteria_analysis(k)
)
generate_report(k, results, name = paste0("report_", basename(EXPORT_ROOT)))
writeLines(capture.output(sessionInfo()), file.path(REP_DIR, "session_info.txt"))
message("done: ", OUT_DIR)
