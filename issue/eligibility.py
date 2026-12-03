from dataclasses import dataclass
from itertools import product

from lesson.requirements import DeskRequirements
from proof.snapshots import EditionSnapshot


@dataclass(frozen=True)
class SafeChoices:
    by_desk: dict[str, tuple[str, ...]]


def select_safe_choices(edition: EditionSnapshot, requirements: DeskRequirements):
    left_categories = requirements.categories['A']
    right_categories = requirements.categories['B']
    left_options = edition.strips['A'].options
    right_options = edition.strips['B'].options
    left_groups = [tuple(option.id for option in left_options if option.category == category)
                   for category in left_categories]
    right_required = set(right_categories)

    # Any valid grant can be reduced to a single representative per required category.
    # For fixed A representatives, every B representative can be chosen from their common neighbors.
    for left in product(*left_groups):
        right_by_category = {}
        for option in right_options:
            if option.category in right_required and all(edition.trials.allows(choice, option.id)
                                                         for choice in left):
                right_by_category.setdefault(option.category, option.id)
        if right_by_category.keys() == right_required:
            return SafeChoices({'A': tuple(sorted(left)), 'B': tuple(sorted(right_by_category.values()))})
    return None
