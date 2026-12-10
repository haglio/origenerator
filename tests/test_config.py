from origenerator import config


def test_custom_poses_are_kept_with_origenerators_own_library_data():
    assert config.CUSTOM_POSES_DIR == config.RECORDS_DIR / "custom_poses"
