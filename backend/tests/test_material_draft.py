"""Check the effective content of a revised material block."""

from uuid import uuid4

import pytest

from backend.materials.drafter import DraftBlockResult, MaterialDraftOutput
from backend.services.materials import _prepare_model_output


@pytest.mark.parametrize("candidate_text", ["原正文", "修订正文"])
def test_revision_preserves_base_block_title(candidate_text: str) -> None:
    block_id = uuid4()
    output = MaterialDraftOutput(
        blocks=[
            DraftBlockResult(
                block_id=block_id,
                title="候选标题",
                candidate_text=candidate_text,
                reason="调整正文表述",
            )
        ]
    )
    base_blocks = [{"block_id": str(block_id), "title": "原有标题", "text": "原正文"}]

    prepared = _prepare_model_output(
        output,
        base_blocks=base_blocks,
        selected_block_ids=[block_id],
        selected_facts=[],
    )

    assert prepared["content"]["blocks"] == base_blocks
