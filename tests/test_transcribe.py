from app.transcribe import merge_chunk_segments, plan_audio_chunks


def test_plan_audio_chunks_covers_duration_with_overlap():
    chunks = plan_audio_chunks(duration=1500, chunk_sec=600, overlap_sec=2)
    default_chunks = plan_audio_chunks(duration=1500)
    assert default_chunks[0] == (0.0, 180.0)
    assert chunks[0] == (0.0, 600.0)
    assert chunks[1][0] == 598.0
    assert chunks[-1][1] == 1500.0


def test_merge_chunk_segments_offsets_to_source_timeline():
    chunk_a = [{"start": 1.0, "end": 3.0, "text": "最初"}]
    chunk_b = [{"start": 0.5, "end": 2.5, "text": "続き"}]
    merged = merge_chunk_segments(
        [
            (0.0, chunk_a),
            (598.0, chunk_b),
        ],
        overlap_sec=2.0,
    )
    assert merged[0]["start"] == 1.0
    assert merged[1]["start"] == 598.5
    assert merged[1]["text"] == "続き"


def test_merge_drops_overlap_duplicates():
    first = [{"start": 598.2, "end": 599.5, "text": "境界の発言"}]
    second = [{"start": 0.2, "end": 1.5, "text": "境界の発言"}]
    merged = merge_chunk_segments([(0.0, first), (598.0, second)], overlap_sec=2.0)
    assert len(merged) == 1
    assert merged[0]["text"] == "境界の発言"
