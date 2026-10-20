def resolve_centre(code, fixed_coords):

    # 1. Fixed centre always wins
    if fixed_coords is not None:
        print("Using fixed centre...")
        return fixed_coords

    # 2. Try known street/locality aliases
    queries = FALLBACK_QUERIES.get(code, [])

    for query in queries:

        print(f"Trying: {query}")

        try:
            lat, lon = ox.geocode(query)

            # Strong Chennai/Madipakkam sanity check
            if (
                12.90 <= lat <= 13.01
                and
                80.15 <= lon <= 80.24
            ):
                print(
                    f"Resolved: "
                    f"{lat:.6f}, {lon:.6f}"
                )

                return lat, lon

            print(
                "Rejected suspicious result:",
                lat,
                lon
            )

        except Exception:
            print("  Not found")

    raise RuntimeError(
        "No trustworthy centre found. "
        "Manual coordinate required."
    )