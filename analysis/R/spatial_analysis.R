# Module D - spatial distribution.
#
# Geometry: the model works in EPSG:32645 (UTM 45N, metres); the exported
# node ends are in that CRS, so the sf lines are built there, checked against
# the model's own length_m, and only then transformed to EPSG:4326 for
# mapping and QGIS. A wrong CRS would show as lengths disagreeing by 100x.

spatial_analysis <- function(k) {
  st <- k$streets
  stopifnot("geometry_wkt" %in% names(st), !anyNA(st$geometry_wkt))
  # Geometry: the mapped polyline (UTM metres). A few OSM lanes carry a
  # truncated polyline, so where it disagrees with the model's length_m by
  # more than 10 % the straight chord between the lane's ends is used
  # instead (and the lane is flagged) - never a silently wrong line.
  st <- st %>% mutate(chord_wkt = sprintf("LINESTRING (%.2f %.2f, %.2f %.2f)", u_x, u_y, v_x, v_y))
  poly  <- st_as_sf(st, wkt = "geometry_wkt", crs = 32645)
  chord <- st_as_sf(st, wkt = "chord_wkt", crs = 32645)
  len_p <- as.numeric(st_length(poly))
  len_c <- as.numeric(st_length(chord))
  use_chord <- abs(len_p - st$length_m) > 0.1 * st$length_m &
    abs(len_c - st$length_m) < abs(len_p - st$length_m)
  geom <- st_geometry(poly)
  geom[use_chord] <- st_geometry(chord)[use_chord]
  lines <- st_sf(st_drop_geometry(st), geometry = geom)
  lines$geometry_source <- ifelse(use_chord, "chord_fallback", "stored")

  # Geographic accuracy: the median lane measured from its geometry must
  # match length_m. A wrong CRS (degrees read as metres) would be off by
  # ~1e5, far outside this tolerance.
  ratio <- as.numeric(st_length(lines)) / pmax(lines$length_m, 1e-9)
  stopifnot(abs(median(ratio) - 1) < 1e-3)
  message(sprintf("CRS check: %d lanes, median length ratio %.6f (EPSG:32645 plane), %d chord fallbacks",
                  nrow(lines), median(ratio), sum(use_chord)))

  joined <- k$edges %>%
    inner_join(lines %>% select(u, v, geometry_source, geometry), by = c("u", "v")) %>%
    st_as_sf() %>%
    st_transform(4326)

  # QGIS-ready layer (WGS84, the same CRS as the viewer geojson).
  quiet <- tryCatch({
    st_write(joined, file.path(TAB_DIR, "D_street_movement.geojson"),
             driver = "GeoJSON", delete_dsn = TRUE, quiet = TRUE)
    TRUE
  }, error = function(e) { message("GeoJSON write skipped: ", conditionMessage(e)); FALSE })

  map <- function(fill_var, title, sub, pal) {
    ggplot(joined, aes(colour = .data[[fill_var]])) +
      geom_sf(linewidth = 1.1) +
      scale_colour_gradientn(colours = pal, labels = label_number(accuracy = 0.001)) +
      labs(title = title, subtitle = sub, colour = NULL, caption = caption_sim()) +
      theme(axis.text = element_blank(), axis.title = element_blank())
  }
  p_flow <- map("mean_count", "Pedestrian flow by lane",
                "Mean entries per seed; graduated line, WGS84 map of the UTM model",
                c("#e8f1f8", "#7fb3d5", "#0072B2", "#0b3d5c"))
  save_fig(p_flow, "D1_flow_map", 7, 5.5)

  p_dens <- map("mean_density_per_m2", "Pedestrian density by lane",
                "Exposure / (time x area)", c("#fdf0e6", "#f5b07a", "#D55E00", "#6b2d00"))
  save_fig(p_dens, "D2_density_map", 7, 5.5)

  p_bott <- map("peak_pedestrians", "Peak concurrent walkers per lane",
                "Bottleneck indicator: the busiest instant seen on each lane",
                c("#f4eef6", "#cfa3d8", "#CC79A7", "#5c1e46"))
  save_fig(p_bott, "D3_bottleneck_map", 7, 5.5)

  p_cent <- map("betweenness", "Network centrality",
                "Edge betweenness on the physical network - where shortest paths meet",
                c("#eef7f0", "#9fd3b0", "#009E73", "#00453a"))
  save_fig(p_cent, "D4_centrality_map", 7, 5.5)

  summary <- joined %>%
    st_drop_geometry() %>%
    group_by(scenario_id) %>%
    summarise(lanes_used = sum(mean_count > 0), lanes = n(),
              flow_total = sum(mean_count),
              dens_max = max(mean_density_per_m2),
              chord_fallbacks = sum(geometry_source == "chord_fallback"),
              .groups = "drop")
  write_table(summary, "D_spatial_summary")
  # The lanes whose stored polyline disagrees with length_m: a data issue
  # worth listing for the GIS audit rather than hiding in a fallback.
  mismatch <- st %>%
    st_drop_geometry() %>%
    mutate(stored_m = round(len_p, 2), chord_m = round(len_c, 2)) %>%
    filter(abs(stored_m - length_m) > 0.1 * length_m) %>%
    transmute(u, v, length_m, stored_m, chord_m)
  write_table(mismatch, "D_geometry_mismatches")
  list(lines = joined, summary = summary)
}
