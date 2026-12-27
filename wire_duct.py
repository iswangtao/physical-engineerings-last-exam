def setup(pdfs, banks, params, *, dual=False):
    """Size assigned ducts by the supplied simplified steady-state model, before lug limits."""
    import math
    import re
    from functools import lru_cache
    from itertools import combinations

    # Vendor §§4.1, 4.7. Subtract two insulation walls from the finished cable
    # diameter. The area of a compact stranded conductor is not its outside area.
    vendor, = (s for path, s in pdfs.items() if "/vendor/" in "/" + path.lower()
               and "superseded" not in path.lower() and "Insulation wall thickness:" in s
               and "How these tables were computed" in s)
    text = " ".join(vendor.split())
    a, b = re.search(r"with a = ([\d.]+) per kelvin for copper and ([\d.]+) per kelvin for aluminium", text).groups()
    rules = params["rules"]
    tc, tref = rules["tc"], rules["r_temp_c"]
    # R(Tc) / R(tref), and ohm/kft -> ohm/m.
    factor = {key: (1 + k*(tc-20)) / (1 + k*(tref-20)) / 304.8
              for key, k in (("CU", float(a)), ("AL", float(b)))}
    areas = {size: int(area) for size, area in re.findall(
        r"(?m)^ +([\d/]+)(?: kcmil)? +(\d{4,}) +\d+\.\d+ +\d+\.\d+", vendor)}
    limits = [(areas[end] if end else math.inf, float(mils)/1000) for mils, end in re.findall(
        r"(\d+) mils (?:[^,]*?through #?([\d/]+)|\d+ kcmil and larger)", text)]
    if not limits or limits[-1][0] != math.inf or limits != sorted(limits):
        raise ValueError("Incomplete insulation wall schedule")

    budget = tc - params["earth_ambient_c"]
    rho = params["soil_thermal_resistivity_k_m_w"]
    concrete = params["encasement_thermal_resistivity_k_m_w"]
    lf = params["load_factor"]

    def make_bank(bank):
        # All length ratios use the same drawing units (inches). L is depth
        # to the bank centroid, whereas image distances use individual depths.
        did, dod = bank["id"], bank["od"]
        depth = bank["cover"] + bank["height"]/2
        db = math.sqrt(4 * bank["width"] * bank["height"] / math.pi)
        rd = rules["rho_pvc"]/math.tau * math.log(dod/did) + rules["air"]
        rearth = rho/math.tau * math.log(4*depth/dod)
        rb = (concrete-rho)/math.tau * math.log(4*depth/db)
        tags = tuple(bank["available"])
        pos = bank["positions"]
        if (set(tags) & set(bank["reserved"]) or len(set(tags)) != len(tags)
                or bank["cover"] < rules["cover_in"]
                or min(y for x, y in pos.values()) - bank["cover"] - dod/2 < rules["concrete_in"]):
            raise ValueError("Invalid duct reservation, cover or encasement")
        indexes = tuple(range(len(tags)))
        xy = [pos[tag] for tag in tags]
        m = [[lf*rho/math.tau * math.log(math.hypot(x-u, y+v)/math.hypot(x-u, y-v))
              if i != j else 0.0 for j, (u, v) in enumerate(xy)]
             for i, (x, y) in enumerate(xy)]

        @lru_cache(None)
        def effects(group):
            return tuple(sum(row[j] for j in group) for row in m)

        @lru_cache(4096)
        def options(free, count):
            # Sets within a circuit are identical. Search each subset once.
            return sorted((max(effects(g)[j] for j in g), g, effects(g))
                          for g in combinations(free, count))

        @lru_cache(8192)
        def place(spec):
            # Each heat term is non-negative. A partial assignment exceeding
            # its temperature allowance or incumbent peak cannot improve later.
            peak, answer = math.inf, None

            def visit(free, groups, heat):
                nonlocal peak, answer
                size, watts, cap = spec[len(groups)]
                for lower, group, coeff in options(free, size):
                    if watts * lower > cap or watts * lower >= peak:
                        break
                    assigned = groups + (group,)
                    updated = tuple(t + watts*u for t, u in zip(heat, coeff))
                    rises = []
                    for slots, (_, _, bound) in zip(assigned, spec):
                        rise = max(updated[i] for i in slots)
                        if rise > bound or rise >= peak:
                            break
                        rises.append(rise)
                    else:
                        if len(assigned) == len(spec):
                            peak = max(rises)
                            answer = tuple(zip(assigned, rises))
                        else:
                            visit(tuple(i for i in free if i not in group), assigned, updated)
            visit(indexes, (), (0.0,)*len(tags))
            return answer

        def assign(items):
            spec, denoms = [], []
            for item in items:
                count, n, od = item["sets"], item["ccc"], item["od"]
                wires, ground = item["wires"], item["egc_od"]
                if (count < 1 or count != int(count) or n <= 0 or wires < n or ground < 0
                        or wires*od**2 + ground**2 > rules["fill_pct"]/100 * did**2
                        or (wires + (ground > 0) == 3 and rules["jam_low"] <= did/od <= rules["jam_high"])):
                    return None
                wall = next(w for area, w in limits if item["cmil"] <= area)
                ri = rules["rho_i"]/math.tau * math.log(od/(od-2*wall))
                nr = n * item["r"] * factor[item["material"]]
                denom = nr * (ri + rd + rearth + rb)
                # Optional sensitivity to treating the tabulated circular mils
                # as a solid circle. Only insulation resistance changes.
                alt = denom
                if dual:
                    equivalent = math.sqrt(item["cmil"])/1000
                    ri_alt = rules["rho_i"]/math.tau * math.log(od/equivalent)
                    alt = nr * (ri_alt + rd + rearth + rb)
                cap = budget - max(denom, alt)*(item["design"]/count)**2
                if cap < 0:
                    return None
                spec.append((int(count), nr*(item["load"]/count)**2, cap))
                denoms.append((denom, alt))
            if sum(size for size, _, _ in spec) > len(tags):
                return None
            layout = place(tuple(spec))
            if layout is None:
                return None
            result = []
            for (group, rise), (denom, alt) in zip(layout, denoms):
                row = dict(ducts=[tags[j] for j in group], rise=rise,
                           amp=math.sqrt((budget-rise)/denom))
                if dual:
                    row["alt_amp"] = math.sqrt((budget-rise)/alt)
                result.append(row)
            return result
        return assign

    prepared = [(tuple(bank["circuits"]), make_bank(bank)) for bank in banks.values()]

    def solve(choices, partial=False):
        """Return one feasible layout minimizing the peak mutual rise in each bank."""
        result = {}
        for ids, assign in prepared:
            selected = [key for key in ids if key in choices]
            if not partial and len(selected) != len(ids):
                return None
            if selected:
                group = assign([choices[key] for key in selected])
                if group is None:
                    return None
                result.update(zip(selected, group))
        return result

    # Relaxation for screening. Parallel sets of a retained circuit still interact.
    solve.partial = lambda choices: solve(choices, partial=True)
    return solve
