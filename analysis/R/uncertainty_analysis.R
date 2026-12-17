# Module F - statistical reliability across independent seeds.
#
# The replication unit is a seed (an independent run), never a timestep: a
# tick's active count is a repeated measure inside one run, so it cannot be
# treated as a new observation. Intervals below are over seeds.

uncertainty_analysis <- function(k) {
  runs <- k$runs
  stat <- function(x) {
    n <- length(x)
    m <- mean(x); s <- sd(x)
    se <- s / sqrt(n)
    half <- qt(0.975, df = n - 1) * se
    # Bootstrap of the mean: assumption-free check beside the t interval.
    set.seed(1)
    boot <- replicate(2000, mean(sample(x, replace = TRUE)))
    tibble(n = n, mean = m, sd = s, se = se, t_low = m - half, t_high = m + half,
           boot_low = quantile(boot, 0.025), boot_high = quantile(boot, 0.975),
           cv = s / m)
  }
  per_scenario <- runs %>%
    group_by(scenario_id) %>%
    group_modify(~ stat(.x$mean_travel_min)) %>%
    ungroup() %>%
    mutate(across(where(is.double), ~ round(.x, 4)))
  write_table(per_scenario, "F_seed_uncertainty")

  # Convergence: how the running mean settles as seeds are added.
  conv <- runs %>%
    group_by(scenario_id) %>%
    arrange(seed, .by_group = TRUE) %>%
    mutate(running_mean = cumsum(mean_travel_min) / seq_along(mean_travel_min),
           running_sd = cumsum(mean_travel_min^2) / seq_along(mean_travel_min) -
             running_mean^2,
           running_half = qt(0.975, pmax(seq_along(mean_travel_min) - 1, 1)) *
             sqrt(pmax(running_sd, 0) / seq_along(mean_travel_min))) %>%
    ungroup()
  p <- ggplot(conv, aes(seed + 1, running_mean, colour = scenario_id)) +
    geom_ribbon(aes(ymin = running_mean - running_half, ymax = running_mean + running_half,
                    fill = scenario_id), alpha = 0.15, colour = NA) +
    geom_line(linewidth = 0.8) +
    labs(title = "Running mean travel time as seeds accumulate",
         subtitle = "Band: 95 % t interval; a flattening line suggests more seeds add little",
         x = "Seeds included", y = "Running mean travel time (min)",
         colour = NULL, fill = NULL, caption = caption_sim())
  save_fig(p, "F1_seed_convergence", 7, 4.2)

  # Mixed model only when lme4 exists (optional; not installed here).
  mixed <- NULL
  if (requireNamespace("lme4", quietly = TRUE)) {
    arrived <- k$trips %>% filter(arrived)
    mixed <- lme4::lmer(travel_min ~ profile + (1 | run_id), data = arrived)
  } else {
    message("lme4 not installed: mixed model skipped (trips are nested in runs).")
  }
  list(per_scenario = per_scenario, convergence = conv, mixed = mixed)
}
