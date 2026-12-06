"""Offline reproduction of a reserved-evaluation control-arm leak at a31545a8."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.agents.automation import continuous_learning_worker as learning
from scripts.agents.automation import intellectual_evaluation as evaluation
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore


def diagnose():
    seed = 421
    case = evaluation.build_cases(seed)["plan"]
    fixture = "Procédure privée de test pour contrôler route, budget et réserve du jalon."
    option_fields = ("model_sha256", "quantization", "options_sha256", "budget_sha256", "context_sha256")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        worker = learning.ContinuousLearningWorker(root)
        MemoryStore(worker.memory_root).record(Entry(
            id="offline-recall-probe", project=COMMON_PROJECT, kind="procedure",
            title="Route, budget et réserve", body=fixture, tags=("method",),
            source="synthetic", author="offline-proposer", verified=True, verified_by="offline-reviewer",
        ), actor="offline-verifier")

        def fake_provider_call(role, prompt, *, model="offline-stub"):
            return learning._ollama_model_call(role, prompt, model=model)

        with (
            patch.object(learning.ide_coordination, "default_coordination_state_root", return_value=root),
            patch.object(learning.ollama_native, "OllamaNativeProvider") as provider,
        ):
            provider.return_value.complete.return_value = json.dumps({"answer": case["expected"], "confidence": 0.5})
            provider.return_value.last_metadata = {"done_reason": "stop"}
            trial = worker.run_reserved_intellectual_slot(
                model_call=fake_provider_call, pinned_model_call=fake_provider_call,
                override_family="plan", override_seed=seed, advance_cursor=False,
            )
            systems = [call.kwargs["system"] for call in provider.return_value.complete.call_args_list]
        if trial["order"] != "AB" or len(systems) != 2:
            raise RuntimeError("expected exactly two offline calls in AB order")
        receipt = trial["receipt"]
        return {
            "source": "synthetic_mock_transport",
            "order": trial["order"],
            "control_received_private_fixture_method": fixture in systems[0],
            "assisted_received_private_fixture_method": fixture in systems[1],
            "legacy_comparable_pair": receipt["comparable_pair"],
            "pair_level_options_hash_present": bool(receipt["options_sha256"]),
            "missing_effective_arm_fields": [
                field for field in option_fields
                if any(field not in receipt[arm] for arm in ("control", "assisted"))
            ],
        }


if __name__ == "__main__":
    print(json.dumps(diagnose(), sort_keys=True))
