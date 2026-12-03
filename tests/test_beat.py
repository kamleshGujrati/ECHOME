from unittest.mock import patch
from django.conf import settings
from django.test import TestCase

from ECHOME.celery_app import app as celery_app
from worker.models import ScheduledTaskLog


class CeleryBeatTests(TestCase):
    def test_beat_schedule_exists_in_django_settings(self):
        schedule = settings.CELERY_BEAT_SCHEDULE
        self.assertIn("check-expired-capsules-every-1-min", schedule)

        entry = schedule["check-expired-capsules-every-1-min"]
        self.assertEqual(entry["task"], "worker.tasks.run_send_notification")
        self.assertEqual(entry["schedule"], 60.0)

    def test_celery_app_loads_beat_schedule(self):
        beat_schedule = celery_app.conf.beat_schedule
        self.assertIn("check-expired-capsules-every-1-min", beat_schedule)

        task_name = beat_schedule["check-expired-capsules-every-1-min"]["task"]
        # Confirm the scheduled task is registered in Celery
        self.assertIn(task_name, celery_app.tasks)

    @patch("worker.tasks.contract.get_expired_data", return_value={"cids": [], "count": 0})
    def test_scheduled_beat_task_executes_and_logs(self, mock_expired):
        task_name = celery_app.conf.beat_schedule["check-expired-capsules-every-1-min"]["task"]
        task_fn = celery_app.tasks[task_name]

        result = task_fn.run()

        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(ScheduledTaskLog.objects.filter(task_name="send_notification").count(), 1)