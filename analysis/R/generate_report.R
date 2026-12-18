# Stage 7 - one structured report per experiment.
#
# Written as Markdown plus a self-contained HTML file (base R only: no
# rmarkdown/pandoc dependency). Sections follow the thesis checklist; every
# claim is either a number from the tables or explicitly marked as an
# interpretation, and no causal conclusion is drawn from an association.

generate_report <- function(k, results, name = "analysis_report") {
  fmt <- function(frame, digits = 3) {
    frame <- as.data.frame(frame)
    num <- vapply(frame, is.numeric, logical(1))
    frame[num] <- lapply(frame[num], round, digits)
    lines <- capture.output(print(frame, row.names = FALSE))
    c("```", lines, "```")
  }
  fig <- function(file) c(sprintf("![%s](figures/%s.png)", file, file), "")
  sc <- paste(unique(as.character(k$trips$scenario_id)), collapse = ", ")

  md <- c(
    "# Kapan Agents Based Modelling Simulation: analysis report",
    "",
    sprintf("Experiment: `%s`  ", basename(EXPORT_ROOT)),
    sprintf("Scenarios: %s  ", sc),
    sprintf("Runs: %d (%d seeds per scenario)  ",
            nrow(k$runs), length(unique(k$runs$seed))),
    sprintf("Generated: %s  ", format(Sys.time(), "%Y-%m-%d %H:%M")),
    "",
    "## Research question",
    "",
    "How does pedestrian movement in the Kapan study block respond to street form,",
    "behavioural profile and scenario conditions - and how reliable are those",
    "differences across independent simulation runs?",
    "",
    "## Experimental configuration",
    "",
    "Gravity demand with core origins (fixed OD seed 20261208), matched seeds",
    "across scenarios, the published behavioural priors, no calibration.",
    "Every table below is **simulated output**, not observed pedestrian data.",
    "",
    "## Main descriptive statistics",
    "",
    fmt(results$movement),
    fig("A1_travel_time_distribution"),
    fig("A2_speed_by_profile"),
    "",
    "## Movement patterns",
    "",
    fig("A3_flow_over_time"),
    fig("A4_route_concentration"),
    fig("A5_route_variants"),
    "",
    "## Street morphology (associations, not effects)",
    "",
    fmt(results$morphology),
    fig("B3_centrality_vs_flow"),
    "",
    "## Behavioural differences",
    "",
    fmt(results$behaviour$omnibus),
    "Pairwise Wilcoxon (Holm-corrected):",
    "",
    fmt(results$behaviour$pairs),
    fig("C1_travel_time_by_profile"),
    "",
    "## Spatial distribution",
    "",
    fmt(results$spatial$summary),
    fig("D1_flow_map"),
    fig("D2_density_map"),
    "",
    "## Scenario comparison (paired by seed)",
    "",
    if (!is.null(results$scenario)) fmt(results$scenario) else "Only one scenario exported.",
    if (!is.null(results$scenario)) fig("E1_paired_seed_dumbbell") else NULL,
    "",
    "## Statistical reliability",
    "",
    fmt(results$uncertainty$per_scenario),
    "Replication unit: an independent seed. Timesteps are repeated measures",
    "inside one run and are never counted as replications.",
    fig("F1_seed_convergence"),
    "",
    "## Sensitivity findings",
    "",
    "Not run in this report: the one-at-a-time and Latin-hypercube sweeps live in",
    "`scripts/sensitivity.py` (they need many more runs than this export).",
    "",
    "## Limitations",
    "",
    "- Synthetic demand and expert-derived priors; no Kapan field counts are used.",
    "- No parameter is calibrated; intervals describe seed variability, not",
    "  uncertainty about the real world.",
    "- Associations between width/centrality and flow are descriptive: the",
    "  network is fixed, so they cannot be read as causal effects.",
    "- Four to eight seeds bound the intervals coarsely; more seeds tighten them.",
    "",
    "## Interpretation",
    "",
    "Statistically detectable differences are reported above with effect sizes.",
    "Whether any of them is a *practically meaningful* urban-design effect",
    "requires field counts and calibration - this report deliberately stops at",
    "the statistical statement.",
    ""
  )
  md_path <- file.path(REP_DIR, paste0(name, ".md"))
  writeLines(md, md_path)

  # Self-contained HTML: figures embedded as base64 data URIs.
  img <- function(file) {
    path <- file.path(FIG_DIR, paste0(file, ".png"))
    if (!file.exists(path)) return("")
    b64 <- base64enc::base64encode(path)
    sprintf('<figure><img src="data:image/png;base64,%s" style="max-width:100%%"><figcaption>%s</figcaption></figure>', b64, file)
  }
  figs <- c("A1_travel_time_distribution", "A2_speed_by_profile", "A3_flow_over_time",
            "A4_route_concentration", "A5_route_variants", "B3_centrality_vs_flow",
            "C1_travel_time_by_profile", "D1_flow_map", "D2_density_map",
            "E1_paired_seed_dumbbell", "F1_seed_convergence")
  html <- c(
    "<!doctype html><html><head><meta charset='utf-8'>",
    sprintf("<title>Kapan analysis - %s</title>", basename(EXPORT_ROOT)),
    "<style>body{font-family:Georgia,serif;max-width:900px;margin:3em auto;padding:0 1em;color:#1b1712;line-height:1.55}",
    "pre{background:#f6f4ef;padding:.7em;overflow:auto;font-size:.8em}figcaption{color:#666;font-size:.85em}",
    "h2{border-bottom:1px solid #ddd;padding-bottom:.2em}</style></head><body>",
    "<h1>Kapan Agents Based Modelling Simulation: analysis report</h1>",
    sprintf("<p>Experiment <code>%s</code> - scenarios %s - %d runs.</p>",
            basename(EXPORT_ROOT), sc, nrow(k$runs)),
    "<p><b>Simulated output under documented priors; not observed pedestrian behaviour.</b></p>",
    sprintf("<h2>Movement</h2><pre>%s</pre>", paste(capture.output(print(results$movement)), collapse = "\n")),
    img("A1_travel_time_distribution"), img("A2_speed_by_profile"),
    img("A3_flow_over_time"), img("A4_route_concentration"), img("A5_route_variants"),
    sprintf("<h2>Morphology</h2><pre>%s</pre>", paste(capture.output(print(results$morphology)), collapse = "\n")),
    img("B3_centrality_vs_flow"),
    sprintf("<h2>Behaviour</h2><pre>%s</pre>", paste(capture.output(print(results$behaviour$omnibus)), collapse = "\n")),
    img("C1_travel_time_by_profile"),
    sprintf("<h2>Spatial</h2><pre>%s</pre>", paste(capture.output(print(results$spatial$summary)), collapse = "\n")),
    img("D1_flow_map"), img("D2_density_map"),
    if (!is.null(results$scenario))
      sprintf("<h2>Scenario comparison</h2><pre>%s</pre>%s",
              paste(capture.output(print(results$scenario)), collapse = "\n"),
              img("E1_paired_seed_dumbbell")) else "",
    sprintf("<h2>Reliability</h2><pre>%s</pre>", paste(capture.output(print(results$uncertainty$per_scenario)), collapse = "\n")),
    img("F1_seed_convergence"),
    "</body></html>"
  )
  html_path <- file.path(REP_DIR, paste0(name, ".html"))
  writeLines(html, html_path)
  message("report: ", md_path, " and ", html_path)
  invisible(md_path)
}
