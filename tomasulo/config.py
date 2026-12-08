import json
from dataclasses import dataclass, field, asdict

# Which functional unit and reservation station type each instruction uses.
# Logic, compare and branch instructions run on the ALU; div shares the multiply/divide unit.
OP_UNIT = {"add": "alu", "sub": "alu", "addi": "alu", "and": "alu", "or": "alu", "xor": "alu",
           "slt": "alu", "beq": "alu", "bne": "alu", "blt": "alu",
           "mul": "mul", "div": "mul", "lw": "mem", "sw": "mem"}
UNIT_TYPES = ("alu", "mul", "mem")
DEFAULT_LATENCY = {"add": 1, "sub": 1, "addi": 1, "and": 1, "or": 1, "xor": 1, "slt": 1,
                   "beq": 1, "bne": 1, "blt": 1, "mul": 4, "div": 10, "lw": 3, "sw": 2}
PREDICTORS = ("2bit", "not_taken", "taken")
PREDICTOR_NAMES = {"2bit": "2-bit predictor", "not_taken": "predict not taken", "taken": "predict taken"}


class ConfigError(Exception):
    pass


@dataclass
class Config:
    issue_width: int = 2
    commit_width: int = 2
    cdb_count: int = 1
    rob_size: int = 16
    pipelined_units: bool = False
    rs_count: dict = field(default_factory=lambda: {"alu": 4, "mul": 2, "mem": 3})
    unit_count: dict = field(default_factory=lambda: {"alu": 2, "mul": 1, "mem": 1})
    latency: dict = field(default_factory=lambda: dict(DEFAULT_LATENCY))
    branch_predictor: str = "2bit"      # how Tomasulo + ROB guesses branches (see PREDICTORS)

    def __post_init__(self):
        self.validate()

    def validate(self):
        for name in ("issue_width", "commit_width", "cdb_count", "rob_size"):
            value = getattr(self, name)
            if not isinstance(value, int) or value < 1:
                raise ConfigError(f"{name} must be a positive integer, got {value!r}")
        if self.branch_predictor not in PREDICTORS:
            raise ConfigError(f"branch_predictor must be one of {list(PREDICTORS)}, got {self.branch_predictor!r}")

        for name, expected in (("rs_count", UNIT_TYPES), ("unit_count", UNIT_TYPES),
                               ("latency", tuple(OP_UNIT))):
            table = getattr(self, name)
            if set(table) != set(expected):
                raise ConfigError(f"{name} must have exactly the keys {sorted(expected)}, got {sorted(table)}")
            for key, value in table.items():
                if not isinstance(value, int) or value < 1:
                    raise ConfigError(f"{name}[{key}] must be a positive integer, got {value!r}")

    def unit_for(self, op: str) -> str:
        return OP_UNIT[op]

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        base = asdict(cls())                      # start from the defaults
        for key, value in data.items():
            if key not in base:
                raise ConfigError(f"unknown config key '{key}'")
            if isinstance(base[key], dict):
                if not isinstance(value, dict):
                    raise ConfigError(f"{key} must be an object")
                base[key].update(value)           # so a file can change just one value, like the mul latency
            else:
                base[key] = value
        return cls(**base)

    @classmethod
    def from_file(cls, path: str) -> "Config":
        with open(path) as f:
            return cls.from_dict(json.load(f))

    def to_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        mode = " · Pipelined" if self.pipelined_units else ""
        return (f"Issue {self.issue_width}-way · ROB {self.rob_size} · "
                f"CDB {self.cdb_count} · Commit {self.commit_width}/cycle · "
                f"{PREDICTOR_NAMES[self.branch_predictor]}{mode}")