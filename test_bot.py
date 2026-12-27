"""Offline checks: favorite selection, sizing, fee/edge math, MPPM
shape, and a Monte Carlo spar of deployment variants (no network)."""
import random
import statistics

import bot


def test_favorite_band_and_fee():
    assert bot.is_favorite(0.90)
    assert bot.is_favorite(0.985)
    assert not bot.is_favorite(0.50)   # coin flip: variance unpaid
    assert not bot.is_favorite(0.995)  # no settlement edge left
    assert abs(bot.fee_per_contract(0.95) - 0.002375) < 1e-9
    assert bot.effective_cost(0.95) < 0.955


def test_selection_one_side_per_event():
    quotes = {
        "A_YES.POLYMARKET": {"ask": 0.93, "bid": 0.92},
        "A_NO.POLYMARKET": {"ask": 0.08, "bid": 0.07},
        "B_NO.POLYMARKET": {"ask": 0.97, "bid": 0.96},
        "C_YES.POLYMARKET": {"ask": 0.55, "bid": 0.54},
        "D_YES.POLYMARKET": {"ask": 0.999, "bid": 0.998},
    }
    events = {"A_YES.POLYMARKET": "evt_a", "A_NO.POLYMARKET": "evt_a",
              "B_NO.POLYMARKET": "evt_b", "C_YES.POLYMARKET": "evt_c",
              "D_YES.POLYMARKET": "evt_d"}
    chosen = bot.select_favorites(quotes, events)
    assert [s for s, _ in chosen] == ["B_NO.POLYMARKET", "A_YES.POLYMARKET"]


def test_stakes_respect_caps():
    chosen = [(f"S{i}_DECEMBER_31_NO.POLYMARKET", 0.88 + 0.005 * i)
              for i in range(20)]
    stakes = bot.target_stakes(100_000, chosen)
    assert all(v <= 100_000 * bot.MAX_NAME_FRAC + 1 for v in stakes.values())
    assert sum(stakes.values()) <= 100_000 * bot.TARGET_DEPLOY_FRAC + 1
    assert sum(stakes.values()) > 100_000 * 0.60
    # Nearer-certain names carry larger stakes than 0.88 favorites.
    assert stakes[chosen[-1][0]] > stakes[chosen[0][0]]


def test_increment_rounding():
    assert bot.round_to_increment(0.935, 0.01) == 0.93
    assert bot.round_to_increment(0.999, 0.01) == 0.99
    assert bot.round_to_increment(0.967, 0.001) == 0.967


def test_mppm_prefers_steady_over_lumpy():
    steady = bot.mppm_gamma10([0.0015] * 8)
    lumpy = bot.mppm_gamma10([0.012] + [0.0] * 7)
    assert steady > lumpy > 0
    assert bot.mppm_gamma10([0.0] * 8) == 0.0


def simulate(deploy_frac, names=30, edge=0.004, trials=4000, seed=7):
    """`names` favorites with asks spread 0.88..0.985, true
    probability ask+edge, settling on day 5.
    Returns (median MPPM, P(MPPM>0), p5 MPPM)."""
    rng = random.Random(seed)
    saved = bot.TARGET_DEPLOY_FRAC
    bot.TARGET_DEPLOY_FRAC = deploy_frac
    chosen = [(f"S{i}_DECEMBER_31_NO.POLYMARKET", 0.88 + 0.105 * i / (names - 1))
              for i in range(names)]
    stakes = bot.target_stakes(100_000, chosen)
    bot.TARGET_DEPLOY_FRAC = saved
    scores = []
    for _ in range(trials):
        profit = 0.0
        for symbol, ask in chosen:
            stake = stakes[symbol]
            contracts = stake / bot.effective_cost(ask)
            if rng.random() < ask + edge:
                profit += contracts - stake
            else:
                profit -= stake
        daily = [0.0] * 4 + [profit / 100_000] + [0.0] * 3
        scores.append(bot.mppm_gamma10(daily))
    scores.sort()
    return (statistics.median(scores),
            sum(1 for s in scores if s > 0) / len(scores),
            scores[len(scores) // 20])


def test_spar_deployment_variants():
    for deploy in (0.3, 0.5, 0.7):
        med, p_pos, p5 = simulate(deploy)
        print(f"deploy={deploy}: median MPPM={med:.3f} "
              f"P(>0)={p_pos:.2f} p5={p5:.3f}")
    # Tournament scoring: fuller deployment raises the median score
    # while the chance of beating par is set by the upset count.
    assert simulate(0.7)[0] > simulate(0.3)[0] > 0
    assert abs(simulate(0.7)[1] - simulate(0.3)[1]) < 0.05


if __name__ == "__main__":
    test_favorite_band_and_fee()
    test_selection_one_side_per_event()
    test_stakes_respect_caps()
    test_increment_rounding()
    test_mppm_prefers_steady_over_lumpy()
    test_spar_deployment_variants()
    print("all checks passed")
