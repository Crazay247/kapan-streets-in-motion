# Module E - scenario comparison, paired by seed.
#
# Conditions are matched: the same demand list (fixed OD seed), the same
# pedestrian population and the same seeds run under each scenario, so a
# seed's two runs differ only by the scenario. Differences are reported with
# both a paired t interval and a signed-rank test, because travel times are
# skewed and the mean difference may still be of interest.

scenario_comparison <- function(k) {
  runs <- k$runs
  sc <- unique(runs$scenario_id)
  if (length(sc) < 2) {
    message("Scenario comparison needs at least two scenarios; skipping.")
    return(NULL)
  }
  a <- sc[1]; b <- sc[2]
  wide <- runs %>%
    select(seed, scenario_id, mean_travel_min, arrived, stranded) %>%
    pivot_wider(names_from = scenario_id, values_from = c(mean_travel_min, arrived, stranded))
  diffs <- wide %>%
    transmute(seed,
              travel_a = .data[[paste0("mean_travel_min_", a)]],
              travel_b = .data[[paste0("mean_travel_min_", b)]],
              delta = travel_b - travel_a)

  tt <- t.test(diffs$delta, mu = 0)
  wt <- suppressWarnings(wilcox.test(diffs$delta, mu = 0, exact = FALSE))
  comp <- tibble(
    scenario_a = as.character(a), scenario_b = as.character(b), n_seeds = nrow(diffs),
    mean_delta_min = mean(diffs$delta),
    ci_low = tt$conf.int[1], ci_high = tt$conf.int[2],
    paired_t_p = tt$p.value, signed_rank_p = wt$p.value,
    mean_a = mean(diffs$travel_a), mean_b = mean(diffs$travel_b)
  ) %>% mutate(across(where(is.double), ~ round(.x, 4)))
  write_table(comp, "E_scenario_travel_time_comparison")

  p1 <- ggplot(diffs, aes(x = travel_a, xend = travel_b, y = reorder(seed, delta), yend = seed)) +
    geom_segment(colour = "grey70", linewidth = 0.6) +
    geom_point(aes(travel_a), colour = OKABE[1], size = 2) +
    geom_point(aes(travel_b), colour = OKABE[4], size = 2) +
    labs(title = sprintf("Mean travel time per seed: %s vs %s", a, b),
         subtitle = "Each row is one seed; points are the two scenario runs of that seed",
         x = "Mean travel time (min)", y = "Seed", caption = caption_sim())
  save_fig(p1, "E1_paired_seed_dumbbell", 7, 4.6)

  # Segment-level difference: only lanes used in at least one scenario.
  seg <- k$edges %>%
    select(scenario_id, u, v, mean_count) %>%
    pivot_wider(names_from = scenario_id, values_from = mean_count, values_fill = 0) %>%
    mutate(delta = .data[[as.character(b)]] - .data[[as.character(a)]])
  top <- seg %>% arrange(delta) %>% slice(c(head(seq_len(12), 6), tail(seq_len(nrow(seg)), 6)))
  p2 <- ggplot(top, aes(x = delta, y = reorder(paste(u, v, sep = " - "), delta))) +
    geom_col(fill = ifelse(top$delta >= 0, OKABE[4], OKABE[1]), width = 0.65) +
    labs(title = "Segments that change most between scenarios",
         subtitle = sprintf("Mean entries per seed: %s minus %s", b, a),
         x = "Change in mean entries", y = NULL, caption = caption_sim())
  save_fig(p2, "E2_segment_difference", 7.5, 4.5)

  comp
}
