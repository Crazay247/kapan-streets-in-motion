# Module G - the four walking criteria of Wozniak & Dziecielski (2023):
# incoherence (SD of heading), coverage (share of network visited),
# completion (share arriving / within 30 min) and pace (mean speed).
# They are reported per replication and averaged by scenario; no single run
# is a result.

criteria_analysis <- function(k) {
  d <- k$criteria
  stopifnot(all(c("scenario_id", "incoherence_deg", "coverage_share",
                  "completion_share", "pace_m_per_min") %in% names(d)))
  by_scenario <- d %>%
    group_by(scenario_id) %>%
    summarise(runs = n(),
              incoherence_deg = mean(incoherence_deg, na.rm = TRUE),
              coverage_share = mean(coverage_share),
              completion_share = mean(completion_share),
              completion_within_30min = mean(completion_within_30min),
              pace_m_per_min = mean(pace_m_per_min),
              .groups = "drop")
  write_table(by_scenario, "G_walking_criteria_by_scenario")

  long <- by_scenario %>%
    select(scenario_id, incoherence_deg, coverage_share, completion_share, pace_m_per_min) %>%
    pivot_longer(-scenario_id, names_to = "criterion", values_to = "value") %>%
    mutate(criterion = factor(criterion, levels = c("completion_share", "coverage_share",
                                                   "pace_m_per_min", "incoherence_deg"),
                              labels = c("Completion (share)", "Coverage (share)",
                                         "Pace (m/min)", "Incoherence (deg SD)")))
  p <- ggplot(long, aes(scenario_id, value, fill = scenario_id)) +
    geom_col(width = 0.6) +
    geom_text(aes(label = round(value, 2)), vjust = -0.3, size = 3) +
    facet_wrap(~criterion, scales = "free_y") +
    scale_fill_manual(values = OKABE, guide = "none") +
    labs(title = "Walking criteria by scenario",
         subtitle = "Mean over independent seeds (one run is an anecdote)",
         x = NULL, y = NULL, caption = caption_sim()) +
    theme(axis.text.x = element_text(angle = 20, hjust = 1))
  save_fig(p, "G1_walking_criteria", 8, 4.5)
  by_scenario
}
