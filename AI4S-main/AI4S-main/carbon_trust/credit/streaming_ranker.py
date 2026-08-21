"""Streaming real-time credit grading with dynamic ranking.

Provides StreamingRanker class for O(log N) real-time grade updates
as episodes complete, replacing v4's batch-only ranking overlay.

v5.0 upgrade: Enables true real-time grading without waiting for all
episodes to complete.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from sortedcontainers import SortedList


@dataclass
class EpisodeGrade:
    """Grade result for a single episode."""
    episode_id: str
    grade: str  # "A", "B", or "C"
    factor: float  # 1.0, 0.7, or 0.3
    percentile: float  # 0.0-1.0
    intensity: float  # g/kWh
    graded_at: str = ""

    def __post_init__(self):
        if not self.graded_at:
            self.graded_at = datetime.now(timezone.utc).isoformat()


class StreamingRanker:
    """Streaming ranking system for real-time credit grading.

    Uses SortedList to maintain ordered intensity distribution, supporting:
    - O(log N) insertion of new episodes
    - O(log N) percentile queries
    - O(log N) grade updates
    - Daily automatic reset

    Usage:
        ranker = StreamingRanker()
        grade = ranker.add_episode("ep_001", 450.5)
        print(grade.grade, grade.percentile, grade.factor)
    """

    def __init__(
        self,
        grade_thresholds: tuple[float, float] = (0.30, 0.70),
        scenario: str = "default",
    ):
        """Initialize streaming ranker.

        Args:
            grade_thresholds: (A_max_percentile, B_max_percentile)
                Default (0.30, 0.70) means:
                - Top 30% (percentile < 0.30) → A
                - Middle 40% (0.30 ≤ percentile < 0.70) → B
                - Bottom 30% (percentile ≥ 0.70) → C
            scenario: Scenario name for tracking
        """
        self._intensity_list: SortedList[tuple[float, str]] = SortedList()
        self._episode_map: dict[str, float] = {}  # episode_id → intensity
        self._grade_map: dict[str, EpisodeGrade] = {}  # episode_id → grade
        self._grade_thresholds = grade_thresholds
        self._scenario = scenario
        self._total_added = 0

    def add_episode(self, episode_id: str, intensity: float) -> EpisodeGrade:
        """Add new episode and return its grade.

        Args:
            episode_id: Unique episode identifier
            intensity: Carbon intensity (g/kWh, consumption side)

        Returns:
            EpisodeGrade with grade, percentile, and factor
        """
        # Insert into sorted list (intensity, episode_id)
        self._intensity_list.add((intensity, episode_id))
        self._episode_map[episode_id] = intensity
        self._total_added += 1

        # Calculate percentile
        percentile = self._calculate_percentile(episode_id)

        # Determine grade
        grade, factor = self._percentile_to_grade(percentile)

        # Create result
        result = EpisodeGrade(
            episode_id=episode_id,
            grade=grade,
            factor=factor,
            percentile=percentile,
            intensity=intensity,
        )

        # Store
        self._grade_map[episode_id] = result

        return result

    def update_episode(
        self, episode_id: str, new_intensity: float
    ) -> list[EpisodeGrade]:
        """Update episode's intensity (triggers re-grading if needed).

        Args:
            episode_id: Episode to update
            new_intensity: New carbon intensity value

        Returns:
            List of affected EpisodeGrades (may include other episodes)
        """
        if episode_id not in self._episode_map:
            return []

        old_intensity = self._episode_map[episode_id]

        # Remove old entry
        self._intensity_list.discard((old_intensity, episode_id))

        # Insert new entry
        self._intensity_list.add((new_intensity, episode_id))
        self._episode_map[episode_id] = new_intensity

        # Re-calculate percentile and grade
        percentile = self._calculate_percentile(episode_id)
        grade, factor = self._percentile_to_grade(percentile)

        result = EpisodeGrade(
            episode_id=episode_id,
            grade=grade,
            factor=factor,
            percentile=percentile,
            intensity=new_intensity,
        )
        self._grade_map[episode_id] = result

        return [result]

    def get_grade(self, episode_id: str) -> Optional[str]:
        """Get current grade for an episode."""
        if episode_id in self._grade_map:
            return self._grade_map[episode_id].grade
        return None

    def get_percentile(self, episode_id: str) -> Optional[float]:
        """Get current percentile for an episode."""
        if episode_id in self._episode_map:
            return self._calculate_percentile(episode_id)
        return None

    def get_episode_grade(self, episode_id: str) -> Optional[EpisodeGrade]:
        """Get full EpisodeGrade for an episode."""
        return self._grade_map.get(episode_id)

    def get_distribution(self) -> dict:
        """Get current grade distribution statistics."""
        total = len(self._intensity_list)
        if total == 0:
            return {"A": 0, "B": 0, "C": 0, "total": 0}

        counts = {"A": 0, "B": 0, "C": 0}
        for intensity, ep_id in self._intensity_list:
            percentile = self._calculate_percentile_for_intensity(intensity)
            grade, _ = self._percentile_to_grade(percentile)
            counts[grade] += 1

        counts["total"] = total
        return counts

    def get_grade_boundaries(self) -> dict:
        """Get current intensity boundaries for each grade."""
        total = len(self._intensity_list)
        if total < 3:
            return {"A_max": float("inf"), "B_max": float("inf")}

        a_threshold_idx = int(total * self._grade_thresholds[0])
        b_threshold_idx = int(total * self._grade_thresholds[1])

        a_max = self._intensity_list[a_threshold_idx][0] if a_threshold_idx < total else float("inf")
        b_max = self._intensity_list[b_threshold_idx][0] if b_threshold_idx < total else float("inf")

        return {"A_max": a_max, "B_max": b_max}

    def reset(self):
        """Reset ranker (daily reset)."""
        self._intensity_list.clear()
        self._episode_map.clear()
        self._grade_map.clear()
        self._total_added = 0

    def _calculate_percentile(self, episode_id: str) -> float:
        """Calculate percentile for an episode (0.0 = best, 1.0 = worst)."""
        if episode_id not in self._episode_map:
            return 0.5

        intensity = self._episode_map[episode_id]
        return self._calculate_percentile_for_intensity(intensity)

    def _calculate_percentile_for_intensity(self, intensity: float) -> float:
        """Calculate percentile for a given intensity value."""
        total = len(self._intensity_list)
        if total == 0:
            return 0.5

        # Find rank (number of episodes with lower intensity)
        # Use bisect_left to find position where (intensity, "") would be inserted
        from bisect import bisect_left
        
        # Convert SortedList to list for bisect (or use index directly)
        rank = self._intensity_list.bisect_left((intensity, ""))

        # Percentile: 0.0 = lowest intensity (best), 1.0 = highest (worst)
        percentile = rank / total

        return percentile

    def _percentile_to_grade(self, percentile: float) -> tuple[str, float]:
        """Convert percentile to grade and factor."""
        a_max, b_max = self._grade_thresholds

        if percentile < a_max:
            return "A", 1.0
        elif percentile < b_max:
            return "B", 0.7
        else:
            return "C", 0.3

    def __len__(self) -> int:
        return len(self._intensity_list)

    def __repr__(self) -> str:
        return f"StreamingRanker(scenario='{self._scenario}', episodes={len(self)})"
