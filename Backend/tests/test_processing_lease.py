import unittest
from datetime import datetime, timedelta, timezone

from app.collections.processing_lease import fetch_job_recovery_available


class FetchJobRecoveryAvailabilityTests(unittest.TestCase):
    def test_deferred_ai_checkpoint_waits_until_provider_retry_time(self):
        now = datetime(2026, 12, 3, 5, 0, tzinfo=timezone(timedelta(hours=7)))
        retry_at = now + timedelta(minutes=10)
        job = {
            "status": "MODEL_UNAVAILABLE",
            "stage": "MODEL_UNAVAILABLE",
            "ai_jobs": [{"status": "DEFERRED", "retry_at": retry_at.isoformat()}],
        }

        self.assertFalse(fetch_job_recovery_available(job, now=now))
        self.assertTrue(fetch_job_recovery_available(job, now=retry_at))

    def test_waiting_ai_job_without_retry_after_is_recoverable(self):
        job = {
            "status": "PROCESSING",
            "stage": "CLASSIFYING_AI_WAITING",
            "ai_jobs": [{"status": "DEFERRED"}],
        }

        self.assertTrue(fetch_job_recovery_available(job))


if __name__ == "__main__":
    unittest.main()
