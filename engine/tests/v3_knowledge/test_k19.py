from research.v3.knowledge.optional import preference_reasons


def test_reject_ineligible_dpo_counts_or_overlap():
    args = dict(pairs=100, families=50, modes=6, min_reviews=2,
                disjoint=True, rights=True, approval=True)
    assert not preference_reasons(**args)
    for key, value in dict(pairs=99, families=49, modes=5, min_reviews=1,
                           disjoint=False, rights=False, approval=False).items():
        assert preference_reasons(**(args | {key: value}))
