from generator.schedule import get_tier_config
from generator.world import build_world
import random


def test_tokens_are_unique_across_generated_world():
    world = build_world(random.Random(42), get_tier_config(100))
    tokens = []
    tokens.extend(project.name for project in world.projects)
    for fact in world.facts:
        tokens.append(fact.entity_name)
        tokens.append(fact.initial_value.rsplit("-", 1)[0])
        tokens.extend(value.rsplit("-", 1)[0] for value in fact.mutation_values)
    assert len(tokens) == len(set(tokens))


def test_traps_are_never_planted_entity_attribute_pairs():
    world = build_world(random.Random(42), get_tier_config(100))
    planted = {(fact.entity_name, fact.attribute) for fact in world.facts}
    for trap in world.traps:
        assert (trap.entity_name, trap.attribute) not in planted
