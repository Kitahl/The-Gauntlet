"""Definition 3.1 for explicit bounded Boolean legality/effect ledgers.

No causal credit for unknown observations. Return witnesses, not claims that
the caller's world labels were measured or that an effect is a formal theorem.
"""

from itertools import product

from .premise_recall import _name, digest

MAX_FEATURES = 10


def run(packet):
    if not isinstance(packet, dict) or set(packet) != {"features", "worlds", "effect"}:
        raise ValueError("INVALID_FEATURE_CAUSE_PACKET")
    features, worlds = packet["features"], packet["worlds"]
    effect = _name(packet["effect"])
    if not isinstance(features, list) or not 1 <= len(features) <= MAX_FEATURES:
        raise ValueError("INVALID_FEATURE_COUNT")
    features = tuple(map(_name, features))
    if len(features) != len(set(features)):
        raise ValueError("DUPLICATE_FEATURE")
    if not isinstance(worlds, list) or len(worlds) > 2 ** len(features):
        raise ValueError("INVALID_VALID_WORLD_COUNT")
    by_bits = {}
    for world in worlds:
        if not isinstance(world, dict) or set(world) != {"bits", "observed"}:
            raise ValueError("EXPECTED_SIGNED_WORLD")
        bits, val = world["bits"], world["observed"]
        if (
            not isinstance(bits, str)
            or len(bits) != len(features)
            or set(bits) - set("01")
            or bits in by_bits
            or (val is not None and type(val) is not bool)
        ):
            raise ValueError("INVALID_OR_DUPLICATE_WORLD")
        by_bits[bits] = val
    valid = sorted(by_bits)
    n = len(features)
    states = [{s: 0 for s in "01"} for _ in features]
    known_yes, known_no, unknown = 0, 0, 0
    for i, w in enumerate(valid):
        bit = 1 << i
        for j, s in enumerate(w):
            states[j][s] |= bit
        val = by_bits[w]
        if val is True:
            known_yes |= bit
        elif val is False:
            known_no |= bit
        else:
            unknown |= bit

    def cover(lits, skip=None):
        mask = (1 << len(valid)) - 1
        for j, s in lits:
            if j != skip:
                mask &= states[j][s]
        return mask

    def first(mask):
        return valid[(mask & -mask).bit_length() - 1]

    causes = []
    for mask in product("*01", repeat=n):
        lits = tuple((i, s) for i, s in enumerate(mask) if s != "*")
        hits = cover(lits)
        if not hits or hits & (known_no | unknown):
            continue
        witnesses = []
        for j, s in lits:
            no = cover(lits, j) & known_no
            if not no:
                break
            witnesses.append({"removed_feature": features[j], "negative_world": first(no)})
        else:
            causes.append(
                {
                    "pattern": "".join(mask),
                    "positive_world": first(hits & known_yes),
                    "matched_count": hits.bit_count(),
                    "deletion_witnesses": witnesses,
                }
            )
    contrasts = []
    for i, feature in enumerate(features):
        pairs = [(w, w[:i] + "1" + w[i + 1 :]) for w in valid if w[i] == "0"]
        pairs = [(w1, w2) for w1, w2 in pairs if w2 in by_bits]
        classified = {}
        for label, endpoints in (("positive", (False, True)), ("negative", (True, False))):
            verified = [pair for pair in pairs if tuple(by_bits[w] for w in pair) == endpoints]
            possible = [
                pair
                for pair in pairs
                if all(by_bits[w] is None or by_bits[w] is e for w, e in zip(pair, endpoints))
            ]
            classified[label] = {
                "status": "OBSERVED"
                if verified
                else "UNKNOWN"
                if possible
                else "NOT_OBSERVED_IN_DECLARED_CENSUS",
                "witness": verified[0] if verified else None,
                "possible_pairs": len(possible),
            }
        contrasts.append({"feature": feature, "declared_legal_pairs": len(pairs), **classified})
    return {
        "schema": "mathfoundry/explicit-feature-causes/dev1",
        "input_digest": digest(packet),
        "status": "COMPLETE_DECLARED_CENSUS"
        if not unknown and valid
        else "PARTIAL_EFFECT_LEDGER"
        if valid
        else "NO_LEGAL_WORLDS",
        "effect": effect,
        "features": features,
        "world_counts": {
            "valid": len(valid),
            "observed_true": known_yes.bit_count(),
            "observed_false": known_no.bit_count(),
            "unknown": unknown.bit_count(),
        },
        "causes": causes,
        "one_feature_contrasts": contrasts,
        "scope": "EXACT_FOR_COMPLETE_SUPPLIED_CENSUS; UNMEASURED_OUTCOMES_NOT_NEGATIVE; LEDGER_NOT_AUTHENTICATED",
    }
