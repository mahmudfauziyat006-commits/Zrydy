from app import build_signature_feature


def test_community_discovery_uses_real_members_without_fake_scores():
    empty = build_signature_feature({'full_name': 'Taylor Member'}, [], '')
    assert empty['matches'] == []
    assert empty['score'] is None
    assert 'do not invent profiles' in empty['summary']

    real_member = {
        'full_name': 'Jordan Creator',
        'username': 'jordancreator',
        'follower_count': 12,
    }
    populated = build_signature_feature(
        {'full_name': 'Taylor Member'},
        [real_member],
        'design',
    )
    assert populated['matches'] == [{
        'name': 'Jordan Creator',
        'username': 'jordancreator',
        'followers': 12,
    }]
    assert populated['score'] is None
    assert populated['focus'] == 'Design'
