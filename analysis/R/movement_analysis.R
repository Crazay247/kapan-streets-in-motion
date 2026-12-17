# Module A - movement: travel times, speeds, flow over time, route variants,
# density, trajectories. Each figure answers one question; none is filler.

movement_analysis <- function(k) {
  arrived <- k$trips %>% filter(arrived)

  # Q1: how long do walks take, and does that differ by street conditions?
  p_time <- ggplot(arrived, aes(travel_min)) +
    geom_histogram(bins = 30, fill = OKABE[1], colour = "white", linewidth = 0.2) +
    facet_wrap(~scenario_id, ncol = 1) +
    labs(title = "Travel time of arrivals",
         subtitle = "One row per scenario; every pedestrian that reached its destination",
         x = "Travel time (min)", y = "Pedestrians", caption = caption_sim())
  save_fig(p_time, "A1_travel_time_distribution", 7, 5)

  # Q2: do profiles walk at different speeds? (Box needs a shared y scale.)
  p_speed <- ggplot(arrived, aes(profile, speed_m_per_min, fill = profile)) +
    geom_boxplot(outlier.size = 0.4, width = 0.6) +
    scale_fill_manual(values = profile_cols, guide = "none") +
    labs(title = "Walking speed by profile",
         subtitle = "Distance walked / travel time, arrivals only",
         x = NULL, y = "Speed (m/min)", caption = caption_sim())
  save_fig(p_speed, "A2_speed_by_profile", 7, 4.2)

  # Q3: how does the population clear over time? Mean line, min-max band of
  # the independent seeds (a band, not a confidence claim).
  flow <- k$timeseries %>%
    group_by(scenario_id, minute) %>%
    summarise(active_mean = mean(active), active_min = min(active),
              active_max = max(active), .groups = "drop")
  p_flow <- ggplot(flow, aes(minute, active_mean, colour = scenario_id, fill = scenario_id)) +
    geom_ribbon(aes(ymin = active_min, ymax = active_max), alpha = 0.18, colour = NA) +
    geom_line(linewidth = 0.8) +
    labs(title = "Pedestrians still walking, over time",
         subtitle = "Line: seed mean; band: seed range",
         x = "Simulated minute", y = "Active pedestrians",
         colour = NULL, fill = NULL, caption = caption_sim())
  save_fig(p_flow, "A3_flow_over_time", 7, 4.2)

  # Q4: where does walking concentrate? Lorenz curve of entry counts.
  lorenz <- k$edges %>%
    group_by(scenario_id) %>%
    arrange(mean_count, .by_group = TRUE) %>%
    mutate(cum_share = cumsum(mean_count) / sum(mean_count),
           lane_share = row_number() / n()) %>%
    ungroup()
  p_lorenz <- ggplot(lorenz, aes(lane_share, cum_share, colour = scenario_id)) +
    geom_abline(linetype = "dashed", colour = "grey60") +
    geom_line(linewidth = 0.9) +
    scale_x_continuous(labels = percent) +
    scale_y_continuous(labels = percent) +
    labs(title = "Concentration of walking across lanes",
         subtitle = "Further from the dashed diagonal = more concentrated",
         x = "Share of lanes (least used first)", y = "Share of all entries",
         colour = NULL, caption = caption_sim())
  save_fig(p_lorenz, "A4_route_concentration", 6.5, 4.5)

  # Q5: route-choice variants (the model draws three documented variants).
  p_variant <- k$trips %>%
    count(profile, variant) %>%
    mutate(variant = factor(variant)) %>%
    ggplot(aes(profile, n, fill = variant)) +
    geom_col(position = "fill", width = 0.7) +
    scale_fill_manual(values = OKABE[c(1, 2, 3)], name = "Variant") +
    scale_y_continuous(labels = percent) +
    labs(title = "Route-choice variants by profile",
         subtitle = "Share of trips drawn under each documented variant",
         x = NULL, y = "Share of trips", caption = caption_sim())
  save_fig(p_variant, "A5_route_variants", 7, 4.2)

  # Q6: density distribution on used lanes (log scale: lanes span orders).
  dens <- k$edges %>% filter(mean_density_per_m2 > 0)
  p_dens <- ggplot(dens, aes(mean_density_per_m2, fill = scenario_id)) +
    geom_histogram(bins = 30, position = "identity", alpha = 0.5, colour = NA) +
    scale_x_log10(labels = label_number(accuracy = 0.001)) +
    labs(title = "Lane density distribution",
         subtitle = "Pedestrian-minutes / (run minutes x lane area), used lanes only, log scale",
         x = expression("Mean density (persons/m"^2*")"), y = "Lanes",
         fill = NULL, caption = caption_sim())
  save_fig(p_dens, "A6_density_distribution", 7, 4.2)

  # Q7: trajectories, when the export kept them: distance from the first point.
  if (!is.null(k$trajectories) && nrow(k$trajectories) > 0) {
    tr <- k$trajectories %>%
      group_by(run_id, agent_id) %>%
      arrange(tick, .by_group = TRUE) %>%
      mutate(d_from_start = sqrt((x - first(x))^2 + (y - first(y))^2)) %>%
      ungroup() %>%
      filter(profile %in% names(profile_cols)) %>%
      mutate(profile = factor(profile, levels = names(profile_cols)))
    p_traj <- ggplot(tr, aes(minute, d_from_start, group = agent_id, colour = profile)) +
      geom_line(alpha = 0.35, linewidth = 0.3) +
      scale_colour_manual(values = profile_cols, guide = "none") +
      facet_wrap(~profile, scales = "free_y") +
      labs(title = "Agent trajectories (sampled)",
           subtitle = "Distance from each walker's first recorded position; one thin line per agent",
           x = "Simulated minute", y = "Distance from start (m)", caption = caption_sim())
    save_fig(p_traj, "A7_trajectories", 8, 5)
  }

  # Descriptive table (tables are the numbers the figures draw).
  desc <- arrived %>%
    group_by(scenario_id) %>%
    summarise(n = n(), travel_mean = mean(travel_min), travel_sd = sd(travel_min),
              travel_median = median(travel_min), speed_mean = mean(speed_m_per_min),
              dist_mean = mean(travelled_m), unlit_share = mean(unlit_m / pmax(travelled_m, 1e-9)),
              .groups = "drop")
  write_table(desc, "A_movement_descriptives")
  desc
}
