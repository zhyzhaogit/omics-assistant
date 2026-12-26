"""Scientific Critic Agent: Adversarial review for causal claims, discordance, and experimental power."""

from omics_assistant.critic.agent import CriticAgent
from omics_assistant.critic.models import (
    CriticFinding,
    CriticReview,
    CriticVerdict,
)

__all__ = [
    "CriticFinding",
    "CriticReview",
    "CriticVerdict",
    "CriticAgent",
]
