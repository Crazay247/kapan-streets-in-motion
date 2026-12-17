# Module B - urban morphology: how street form relates to movement.
# Relationships are descriptive associations on simulated output; a
# correlation here is not a causal effect of width or centrality on walking.

morphology_analysis <- function(k) {
  e <- k$edges

  scatter <- function(xvar, yvar, title, sub, xlab, ylab, log_y = FALSE) {
    p <- ggplot(e, aes(.data[[xvar]], .data[[yvar]], colour = core)) +
      geom_point(alpha = 0.35, size = 0.9) +
      geom_smooth(method = "loess", formula = y ~ x, linewidth = 0.8, se = FALSE) +
      scale_colour_manual(values = c(`TRUE` = OKABE[4], `FALSE` = "grey55"),
                          labels = c(`TRUE` = "Focus block", `FALSE` = "Wider network"),
                          name = NULL) +
      labs(title = title, subtitle = sub, x = xlab, y = ylab, caption = caption_sim())
    if (log_y) p <- p + scale_y_log10(labels = label_number(accuracy = 0.001))
    p
  }

  p1 <- scatter("width_m", "mean_density_per_m2",
                "Street width vs pedestrian density",
                "Density = exposure / (time x area); wider lanes need more walkers for the same density",
                "Lane width (m)", expression("Mean density (persons/m"^2*")"), log_y = TRUE)
  save_fig(p1, "B1_width_vs_density", 6.5, 4.5)

  p2 <- scatter("width_m", "mean_count",
                "Street width vs pedestrian flow",
                "Entries into the lane over all seeds",
                "Lane width (m)", "Mean entries per seed")
  save_fig(p2, "B2_width_vs_flow", 6.5, 4.5)

  p3 <- scatter("betweenness", "mean_count",
                "Network centrality vs pedestrian flow",
                "Betweenness on the physical network (shortest by walked length), averaged over both ends",
                "Edge betweenness centrality", "Mean entries per seed")
  save_fig(p3, "B3_centrality_vs_flow", 6.5, 4.5)

  # Typology comparison: movement per street kind.
  typo <- e %>% filter(!is.na(kind))
  p4 <- ggplot(typo, aes(kind, mean_count, fill = kind)) +
    geom_violin(scale = "width", width = 0.7, alpha = 0.6, colour = NA) +
    geom_boxplot(width = 0.14, outlier.size = 0.3, fill = "white") +
    scale_fill_manual(values = rep(OKABE, length.out = n_distinct(typo$kind)), guide = "none") +
    labs(title = "Pedestrian flow by street typology",
         subtitle = "OSM highway class; violin width is the density of lanes",
         x = NULL, y = "Mean entries per seed", caption = caption_sim())
  save_fig(p4, "B4_typology_comparison", 7, 4.2)

  # Association table: Spearman (rank) because counts and widths are not
  # normal and the relation need not be linear.
  assoc <- function(x, y) {
    test <- suppressWarnings(cor.test(x, y, method = "spearman", exact = FALSE))
    tibble(variable_x = deparse(substitute(x)), variable_y = deparse(substitute(y)),
           rho = unname(test$estimate), p_value = test$p.value, n = length(x))
  }
  tab <- bind_rows(
    assoc(e$width_m, e$mean_density_per_m2),
    assoc(e$width_m, e$mean_count),
    assoc(e$betweenness, e$mean_count),
    assoc(e$closeness, e$mean_count),
    assoc(e$degree_mean, e$mean_count)
  ) %>% mutate(across(c(rho, p_value), ~ round(.x, 5)))
  write_table(tab, "B_morphology_associations")
  tab
}
