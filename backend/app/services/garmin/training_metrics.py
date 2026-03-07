"""Training load derived metrics calculator.

Implements EWMA, ACWR, TSB, monotony, strain, and rolling-sum metrics
from daily activity training loads. See garmin_data_extraction_guide.md Section 9.
"""

import math
import logging
from datetime import date, timedelta
from statistics import mean, stdev

logger = logging.getLogger(__name__)


class TrainingMetricsCalculator:
    ACUTE_SPAN = 7
    CHRONIC_SPAN = 28

    def __init__(self, daily_loads: dict[str, float]):
        """
        Args:
            daily_loads: mapping of ISO date strings to total training load for that day.
        """
        self._daily_loads = daily_loads

    def calculate_metrics(self, start_date: date, end_date: date) -> list[dict]:
        """Compute all derived training metrics for [start_date, end_date].

        Requires warm-up data before start_date for accurate EWMA values.
        Returns a list of dicts, one per day in the output range.
        """
        # 1. Build dense daily series from earliest available data to end_date
        all_dates = sorted(self._daily_loads.keys())
        if not all_dates:
            return self._empty_range(start_date, end_date)

        series_start = min(date.fromisoformat(all_dates[0]), start_date - timedelta(days=56))
        days = []
        current = series_start
        while current <= end_date:
            days.append(current)
            current += timedelta(days=1)

        loads = [self._daily_loads.get(d.isoformat(), 0.0) for d in days]
        n = len(days)

        # 2. Compute EWMA arrays
        acute_alpha = 2.0 / (self.ACUTE_SPAN + 1)
        chronic_alpha = 2.0 / (self.CHRONIC_SPAN + 1)

        acute_ewma = [0.0] * n
        chronic_ewma = [0.0] * n
        acute_ewma[0] = loads[0]
        chronic_ewma[0] = loads[0]
        for i in range(1, n):
            acute_ewma[i] = acute_alpha * loads[i] + (1 - acute_alpha) * acute_ewma[i - 1]
            chronic_ewma[i] = chronic_alpha * loads[i] + (1 - chronic_alpha) * chronic_ewma[i - 1]

        # 3. Rolling 7-day sum via prefix sums
        prefix = [0.0] * (n + 1)
        for i in range(n):
            prefix[i + 1] = prefix[i] + loads[i]

        def rolling_sum_7(idx: int) -> float:
            lo = max(0, idx - 6)
            return prefix[idx + 1] - prefix[lo]

        # 4. Build output for the requested range
        results = []
        for i, d in enumerate(days):
            if d < start_date:
                continue

            daily_load = loads[i]
            a_ewma = acute_ewma[i]
            c_ewma = chronic_ewma[i]

            # Chronic uncoupled: shifted by 7 days
            chronic_unc = chronic_ewma[i - 7] if i >= 7 else None

            # ACWR uncoupled
            acwr_unc = None
            if chronic_unc and chronic_unc > 0:
                acwr_unc = round(a_ewma / chronic_unc, 4)

            # Log ratio
            log_r = None
            if acwr_unc and acwr_unc > 0:
                log_r = round(math.log(acwr_unc), 4)

            # TSB (Training Stress Balance)
            tsb = round(c_ewma - a_ewma, 2)

            # Ramp rate (change in chronic EWMA over 7 days)
            ramp = None
            if i >= 7:
                ramp = round(c_ewma - chronic_ewma[i - 7], 2)

            # Monotony and strain (7-day window)
            monotony = None
            strain = None
            if i >= 6:
                window = loads[i - 6: i + 1]
                weekly_load = sum(window)
                if weekly_load >= 50:
                    try:
                        m = mean(window)
                        s = stdev(window)
                        if s > 0:
                            monotony = round(m / s, 2)
                            strain = round(weekly_load * monotony, 2)
                    except Exception:
                        pass

            # Acute 7-day sum
            a7sum = round(rolling_sum_7(i), 2)

            # Chronic 28-day average of the acute 7-day sum
            c28avg = None
            if i >= 27:
                sums_28 = [rolling_sum_7(j) for j in range(i - 27, i + 1)]
                c28avg = round(mean(sums_28), 2)

            # ACWR 7d/28d coupled
            acwr_7d28d = None
            if c28avg and c28avg > 0:
                acwr_7d28d = round(a7sum / c28avg, 4)

            # ACWR 7d/28d uncoupled (exclude most recent 7 days from chronic)
            acwr_7d28d_unc = None
            if i >= 34:
                sums_21 = [rolling_sum_7(j) for j in range(i - 34, i - 6)]
                c28avg_unc = mean(sums_21) if sums_21 else None
                if c28avg_unc and c28avg_unc > 0:
                    acwr_7d28d_unc = round(a7sum / c28avg_unc, 4)

            results.append({
                "date": d.isoformat(),
                "daily_load": round(daily_load, 2),
                "acute_ewma": round(a_ewma, 2),
                "chronic_ewma": round(c_ewma, 2),
                "chronic_uncoupled": round(chronic_unc, 2) if chronic_unc is not None else None,
                "acwr_uncoupled": acwr_unc,
                "log_ratio": log_r,
                "tsb": tsb,
                "ramp_7d": ramp,
                "monotony_7d": monotony,
                "strain_7d": strain,
                "acute_7d_sum": a7sum,
                "chronic_28d_avg": c28avg,
                "acwr_7d28d": acwr_7d28d,
                "acwr_7d28d_uncoupled": acwr_7d28d_unc,
            })

        return results

    def _empty_range(self, start_date: date, end_date: date) -> list[dict]:
        """Return zero-filled entries when no load data exists."""
        results = []
        current = start_date
        while current <= end_date:
            results.append({
                "date": current.isoformat(),
                "daily_load": 0.0,
                "acute_ewma": 0.0,
                "chronic_ewma": 0.0,
                "chronic_uncoupled": None,
                "acwr_uncoupled": None,
                "log_ratio": None,
                "tsb": 0.0,
                "ramp_7d": None,
                "monotony_7d": None,
                "strain_7d": None,
                "acute_7d_sum": 0.0,
                "chronic_28d_avg": None,
                "acwr_7d28d": None,
                "acwr_7d28d_uncoupled": None,
            })
            current += timedelta(days=1)
        return results
