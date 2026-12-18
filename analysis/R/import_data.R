# Read and validate one analysis export (scripts/export_analysis.py).
#
# Raw tables stay as exported; this only checks the contract (keys present,
# no silent gaps) and adds factor levels so every figure orders profiles
# and scenarios consistently.

read_export <- function(root = EXPORT_ROOT) {
  read_one <- function(...) readr::read_csv(file.path(root, ...),
                                           show_col_types = FALSE, progress = FALSE)
  d <- list(
    trips      = read_one("raw", "trips.csv"),
    timeseries = read_one("raw", "timeseries.csv"),
    edges_seed = read_one("raw", "edges_by_seed.csv"),
    edges      = read_one("processed", "edges_mean.csv"),
    streets    = read_one("processed", "street_attributes.csv"),
    runs       = read_one("processed", "experiment_summary.csv"),
    criteria   = read_one("processed", "evaluation_criteria.csv")
  )
  traj <- file.path(root, "raw", "trajectories.csv")
  d$trajectories <- if (file.exists(traj)) read_one("raw", "trajectories.csv") else NULL

  # Contract: the columns every downstream module assumes.
  stopifnot(
    all(c("agent_id", "profile", "travel_min", "travelled_m", "arrived",
          "run_id", "scenario_id", "seed") %in% names(d$trips)),
    all(c("scenario_id", "u", "v", "mean_count", "mean_density_per_m2",
          "length_m", "width_m") %in% names(d$edges)),
    all(c("u", "v", "betweenness", "closeness", "u_x", "v_x") %in% names(d$streets)),
    !anyNA(d$edges$mean_count),
    !anyNA(d$trips$travel_min[d$trips$arrived])
  )
  d$trips <- d$trips %>%
    mutate(arrived = as.logical(arrived),
           profile = factor(profile, levels = names(profile_cols)),
           scenario_id = factor(scenario_id, levels = sort(unique(scenario_id))),
           speed_m_per_min = ifelse(arrived & travel_min > 0,
                                    travelled_m / travel_min, NA_real_))
  # Centrality is a property of the street, kept in its own table; join it to
  # the movement table on the unordered end pair.
  centrality <- d$streets %>%
    transmute(u = pmin(u, v), v = pmax(u, v), betweenness, closeness, degree_mean)
  d$edges <- d$edges %>%
    left_join(centrality, by = c("u", "v")) %>%
    mutate(scenario_id = factor(scenario_id, levels = levels(d$trips$scenario_id)))
  d$runs <- d$runs %>%
    mutate(scenario_id = factor(scenario_id, levels = levels(d$trips$scenario_id)))
  d
}
