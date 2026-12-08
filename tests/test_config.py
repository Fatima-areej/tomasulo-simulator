import pytest
from tomasulo.config import Config, ConfigError

def test_defaults_match_readme():
    c = Config()
    assert (c.issue_width, c.commit_width, c.cdb_count, c.rob_size) == (2, 2, 1, 16)
    assert c.latency["mul"] == 4 and c.unit_count["mul"] == 1

def test_partial_override_keeps_other_values():
    c = Config.from_dict({"latency": {"mul": 10}})
    assert c.latency["mul"] == 10
    assert c.latency["add"] == 1 and c.latency["div"] == 10 and c.latency["lw"] == 3

def test_configs_do_not_share_dicts():
    a, b = Config(), Config()
    a.latency["mul"] = 99
    assert b.latency["mul"] == 4

@pytest.mark.parametrize("bad", [
    {"rob_size": 0},
    {"isue_width": 4},                 # typo
    {"latency": {"mod": 5}},           # unknown op
    {"branch_predictor": "always"},
    {"unit_count": {"alu": -1}},
])
def test_invalid_config_rejected(bad):
    with pytest.raises(ConfigError):
        Config.from_dict(bad)