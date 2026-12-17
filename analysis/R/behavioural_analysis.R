# Module C - behaviour: how the six profiles differ in outcome.
#
# Tests are chosen for the data structure: one row per pedestrian, six
# independent groups, skewed travel times -> Kruskal-Wallis omnibus and
# pairwise Wilcoxon with Holm correction (not an ANOVA on raw minutes).
# A pedestrian is the independent unit; a tick is not a replication.

behavioural_analysis <- function(k) {
  arrived <- k$trips %>% filter(arrived)

  p1 <- ggplot(arrived, aes(profile, travel_min, fill = profile)) +
    geom_violin(scale = "width", width = 0.75, alpha = 0.55, colour = NA) +
    geom_boxplot(width = 0.12, outlier.size = 0.3, fill = "white") +
    scale_fill_manual(values = profile_cols, guide = "none") +
    labs(title = "Travel time by pedestrian profile",
         subtitle = "Violin: distribution shape; box: median and quartiles",
         x = NULL, y = "Travel time (min)", caption = caption_sim())
  save_fig(p1, "C1_travel_time_by_profile", 7.5, 4.3)

  p2 <- ggplot(arrived, aes(profile, unlit_m / pmax(travelled_m, 1e-9), fill = profile)) +
    geom_col(position = "dodge", width = 0.6,
             data = arrived %>% group_by(profile) %>%
               summarise(share = mean(unlit_m / pmax(travelled_m, 1e-9)), .groups = "drop"),
             aes(y = share)) +
    scale_fill_manual(values = profile_cols, guide = "none") +
    scale_y_continuous(labels = percent) +
    labs(title = "Share of walked distance on unlit lanes",
         subtitle = "Mean per profile; lighting weight drives the differences",
         x = NULL, y = "Unlit share of distance", caption = caption_sim())
  save_fig(p2, "C2_unlit_share_by_profile", 6.5, 4.2)

  # Omnibus + pairwise tests, reported together with effect size (epsilon^2).
  kw <- kruskal.test(travel_min ~ profile, data = arrived)
  eps2 <- unname(kw$statistic) / (nrow(arrived) - 1)
  pairs <- pairwise.wilcox.test(arrived$travel_min, arrived$profile,
                               p.adjust.method = "holm", exact = FALSE)
  pair_tab <- as.data.frame(as.table(pairs$p.value)) %>%
    filter(!is.na(Freq)) %>%
    rename(profile_a = Var1, profile_b = Var2, p_holm = Freq) %>%
    mutate(p_holm = round(p_holm, 5))
  write_table(pair_tab, "C_pairwise_wilcoxon_travel_time")
  omnibus <- tibble(test = "Kruskal-Wallis", statistic = unname(kw$statistic),
                    df = unname(kw$parameter), p_value = kw$p.value,
                    epsilon_squared = round(eps2, 4), n = nrow(arrived))
  write_table(omnibus, "C_kruskal_wallis_travel_time")

  # Where profiles actually diverge: routing weights they carry.
  weights <- arrived %>%
    group_by(profile) %>%
    summarise(trips = n(), mean_travel = mean(travel_min), sd_travel = sd(travel_min),
              mean_distance = mean(travelled_m), mean_speed = mean(speed_m_per_min),
              mean_reroutes = mean(reroutes), .groups = "drop")
  write_table(weights, "C_profile_outcomes")
  list(omnibus = omnibus, pairs = pair_tab, outcomes = weights)
}
