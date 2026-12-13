from research.v3.knowledge.optional import expansion_reasons


def test_learning_curve_requires_paired_dev_inputs_and_adjudication():
    assert expansion_reasons(None, 2, approval=True)
    assert expansion_reasons(0.029, 2, approval=True)
    assert expansion_reasons(0.03, 1, approval=True)
    assert expansion_reasons(0.03, 2, approval=False)
    assert expansion_reasons(float("nan"), 2, approval=True)
    assert not expansion_reasons(0.03, 2, approval=True)
