from app import feed_recommendation_reason


def test_for_you_explains_popular_posts_using_visible_engagement():
    post = {"like_count": 2, "comment_count": 1, "repost_count": 1}

    assert feed_recommendation_reason(post, "for_you") == "Popular with the Zrydy community"


def test_for_you_labels_low_engagement_posts_as_recently_shared():
    post = {"like_count": 0, "comment_count": 1, "repost_count": 0}

    assert feed_recommendation_reason(post, "for_you") == "Recently shared with the community"


def test_following_feed_does_not_show_a_false_recommendation_reason():
    post = {"like_count": 100, "comment_count": 50, "repost_count": 20}

    assert feed_recommendation_reason(post, "following") == ""
