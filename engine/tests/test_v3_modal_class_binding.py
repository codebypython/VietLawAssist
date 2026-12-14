import asyncio
from types import SimpleNamespace
import pytest
from research.v3.unified import p18_baseline as runner

APP = "vietlaw-p18-research-" + "f" * 32


class Missing(Exception):
    pass


def client(events, reason):
    class Cls:
        @staticmethod
        def from_name(name, worker, **options):
            assert name == APP and worker == "VietLawInferenceWorker"
            assert options["environment_name"] == runner.RESEARCH_ENVIRONMENT
            async def hydrate():
                events.append(options.get("version"))
                if options.get("version") == 1:
                    raise reason
            return SimpleNamespace(hydrate=SimpleNamespace(aio=hydrate), object_id="cs-abcdefghijk")
    return SimpleNamespace(Cls=Cls, exception=SimpleNamespace(NotFoundError=Missing))


def test_class_fallback_requires_single_version_before_and_after(monkeypatch):
    log = []
    monkeypatch.setattr(runner, "check_first_deployment", lambda name: log.append("v1"))
    result = asyncio.run(runner.research_class(client(log, Missing("Function 'VietLawInferenceWorker.*' not found")),
                                               APP, 1))
    assert result.object_id == "cs-abcdefghijk"
    assert log == [1, "v1", None, "v1"]


@pytest.mark.parametrize("history", [[], [{"version": "v2"}], [{"version": "v2"}, {"version": "v1"}], None])
def test_ambiguous_history_blocks_dispatch(monkeypatch, history):
    import json
    log = []
    def history_result(cmd, **kw):
        assert APP in cmd and runner.RESEARCH_WORKSPACE in cmd and runner.RESEARCH_ENVIRONMENT in cmd
        return SimpleNamespace(returncode=0, stdout=json.dumps(history).encode())
    monkeypatch.setattr(runner.subprocess, "run", history_result)
    with pytest.raises(ValueError):
        asyncio.run(runner.research_class(client(log, Missing("Function 'VietLawInferenceWorker.*' not found")), APP, 1))
    assert log == [1]


@pytest.mark.parametrize("reason", [Missing("App not found"), RuntimeError("GPU unavailable")])
def test_unrelated_lookup_error_does_not_change_resolution(monkeypatch, reason):
    events = []
    with pytest.raises(type(reason)):
        asyncio.run(runner.research_class(client(events, reason), APP, 1))
    assert events == [1]
