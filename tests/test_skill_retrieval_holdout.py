import json
import re
from pathlib import Path

import pytest

from services.agent_runtime.app.native_agent.skills import SkillRegistry


@pytest.mark.parametrize("language", ["zh", "en"])
def test_independent_holdout_top_three_recall(language):
    path = Path(__file__).parent / "fixtures" / "skill-retrieval-holdout.json"
    # Preserve duplicate JSON keys so they cannot silently replace a question pair.
    entries = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=list)
    view, _ = SkillRegistry().build_run_view()
    ids = {skill_id for skill_id, _ in entries}
    assert len(entries) == len(ids) == 93
    assert ids == set(view.documents)

    misses = []
    for skill_id, pair in entries:
        assert isinstance(pair, list) and len(pair) == 2, skill_id
        zh, en = pair
        assert re.search(r"[\u4e00-\u9fff]", zh), skill_id
        assert re.search(r"[a-zA-Z]", en) and not re.search(r"[\u4e00-\u9fff]", en), skill_id
        query = zh if language == "zh" else en
        if skill_id not in [item["id"] for item in view.search(query, limit=3)]:
            misses.append(skill_id)

    hits = len(entries) - len(misses)
    print(f"{language} Top 3: {hits}/{len(entries)}, misses: {misses}")
    assert hits / len(entries) >= 0.95, misses
