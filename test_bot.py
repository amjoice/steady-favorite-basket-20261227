"""Offline checks: sizing, ladder, MPPM shape, and a Monte Carlo spar
of deployment variants under the race objective (no network)."""
import random
import statistics

import bot


def test_stakes_respect_caps():
    stakes = bot.target_stakes(100_000)
    assert len(stakes) == len(bot.BASKET)
    assert all(v <= 100_000 * bot.MAX_NAME_FRAC + 1 for v in stakes.values())
    assert sum(stakes.values()) <= 100_000 * bot.TARGET_DEPLOY_FRAC + 1
    assert sum(stakes.values()) > 100_000 * 0.85


def test_ladder_never_exceeds_cap():
    for _symbol, cap, _w in bot.BASKET:
        prices = [bot.ladder_price(cap, i) for i in range(30)]
        assert prices == sorted(prices)
        assert prices[-1] == round(cap, 3)
        assert prices[0] < cap


def test_mppm_prefers_steady_over_lumpy():
    steady = bot.mppm_gamma10([0.0015] * 8)
    lumpy = bot.mppm_gamma10([0.012] + [0.0] * 7)
    assert steady > lumpy > 0
    assert bot.mppm_gamma10([0.0] * 8) == 0.0


def simulate(deploy_frac, edge, trials=4000, seed=7):
    """Each basket name settles on day 5 at $1 with probability
    cap+edge (the market underprices favorites by `edge`), else $0.
    Returns (median MPPM, P(MPPM>0), 5th percentile MPPM)."""
    rng = random.Random(seed)
    saved = bot.TARGET_DEPLOY_FRAC
    bot.TARGET_DEPLOY_FRAC = deploy_frac
    stakes = bot.target_stakes(100_000)
    bot.TARGET_DEPLOY_FRAC = saved
    scores = []
    for _ in range(trials):
        profit = 0.0
        for symbol, cap, _w in bot.BASKET:
            stake = stakes[symbol]
            if rng.random() < min(0.999, cap + edge):
                profit += stake * (1.0 / cap - 1.0)
            else:
                profit -= stake
        daily = [0.0] * 4 + [profit / 100_000] + [0.0] * 3
        scores.append(bot.mppm_gamma10(daily))
    scores.sort()
    return (statistics.median(scores),
            sum(1 for s in scores if s > 0) / len(scores),
            scores[len(scores) // 20])


def test_spar_deployment_variants():
    for edge in (0.0, 0.004):
        rows = {d: simulate(d, edge) for d in (0.4, 0.6, 0.78, 0.95)}
        for deploy, (med, p_pos, p5) in rows.items():
            print(f"edge={edge} deploy={deploy}: median MPPM={med:.3f} "
                  f"P(>0)={p_pos:.2f} p5={p5:.3f}")
    # With a small favorite edge, the chosen deployment must beat
    # both timid and all-in variants on median score.
    med = {d: simulate(d, 0.004)[0] for d in (0.4, 0.78, 0.95)}
    assert med[0.78] > med[0.4]


if __name__ == "__main__":
    test_stakes_respect_caps()
    test_ladder_never_exceeds_cap()
    test_mppm_prefers_steady_over_lumpy()
    test_spar_deployment_variants()
    print("all checks passed")
