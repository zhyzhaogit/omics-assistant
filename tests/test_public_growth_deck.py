import hashlib

import pytest

from scripts import build_public_deck as public
from scripts.eval_holdout import load_deck


@pytest.mark.parametrize("image", [None, "omics-assistant-executor-r-base:v3.2.1"])
def test_public_deck_roundtrip_with_synthetic_csv(tmp_path, monkeypatch, capsys, image):
    expected_image = image or "omics-assistant-executor-r-base:latest"
    # Keep the offline test independent of Docker and the original observations.
    samples = {
        "PlantGrowth": "weight,group\n" + "1,ctrl\n" * 9 + "11,ctrl\n",
        "ToothGrowth": "len,supp,dose\n" + "2,OJ,1.0\n" * 10 + "3,VC,1\n" * 10 + "4,VC,0.5\n" * 10,
    }
    monkeypatch.setattr(
        public,
        "REFERENCE",
        {
            "PlantGrowth": {"ctrl": (2, 10**0.5, 1)},
            "ToothGrowth": {"OJ_1": (2, 0, 2), "VC_1": (3, 0, 3), "VC_0.5": (4, 0, 4)},
        },
    )
    monkeypatch.setattr(public, "CSV_SHA256", {k: hashlib.sha256(v.encode()).hexdigest() for k, v in samples.items()})

    def export(command):
        assert command[:6] == ["docker", "run", "--rm", "--network", "none", "--pull=never"]
        assert command[6:9] == ["--entrypoint", "Rscript", expected_image]
        return next(data.encode() for name, data in samples.items() if name in command[-1])

    monkeypatch.setattr(public.subprocess, "check_output", export)
    path = tmp_path / "growth.json"
    args = ["--deck", str(path)]
    if image:
        args.extend(["--image", image])
    assert public.main(args) == 0
    deck = load_deck(path, capsys.readouterr().out.strip())
    assert [case.id for case in deck.cases] == list(samples)
    for case in deck.cases:
        files, truth = case.task()["bundle"]()
        assert truth is None
        assert files == [(f"{case.id}.csv", samples[case.id].encode(), "text/csv")]
        assert case.output in case.prompt
    plant, tooth = deck.cases
    assert not plant.matches(b"group,n,mean,sd,median\nctrl,10,2,3,1\n")  # population SD
    assert not tooth.matches(b"group,n,mean,sd,median\nOJ_1,10,2,0,2\nVC,20,3.5,0.513,3.5\n")
    with pytest.raises(FileExistsError):
        public.main(args)
    samples["PlantGrowth"] = samples["PlantGrowth"].replace("11,", "12,")
    with pytest.raises(ValueError, match="digest mismatch"):
        public.export_csv("PlantGrowth", expected_image)
    with pytest.raises(ValueError, match="independent reference mismatch"):
        public.build_case("PlantGrowth", samples["PlantGrowth"])


@pytest.mark.parametrize("name, count", [("PlantGrowth", 3), ("ToothGrowth", 6)])
def test_frozen_reference_rejects_incomplete_observations(name, count):
    assert len(public.REFERENCE[name]) == count
    with pytest.raises(ValueError, match="independent reference mismatch"):
        public.build_case(name, "")
