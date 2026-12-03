
from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

from celery import shared_task

import logging

from django.utils import timezone
from django.utils.timezone import now

from .models import ScheduledTaskLog
from .utility_functions import utility_functions

from ECHOME.SMTP import send_email_with_attachment
from ECHOME.models import TimeCapsule, File as FileModel
from ECHOME.BLOCK_CHAIN import ChainContract
from ECHOME.IPFS import FilebaseIPFS

logger = logging.getLogger(__name__)


# ==================================================
# LAZY CLIENT INITIALIZATION
# ==================================================

@lru_cache(maxsize=1)
def get_contract():
    logger.info("Initializing ChainContract")
    return ChainContract()


@lru_cache(maxsize=1)
def get_ipfs_client():
    logger.info("Initializing FilebaseIPFS")
    return FilebaseIPFS()


@lru_cache(maxsize=1)
def get_utility_client():
    logger.info("Initializing utility_functions")
    return utility_functions()


# ==================================================
# SEND NOTIFICATION
# ==================================================

def send_notification():

    log_entry = ScheduledTaskLog.objects.create(
        task_name="send_notification",
        status="running"
    )

    try:

        logger.info("Executing notification task")

        contract = get_contract()

        expired_data = contract.get_expired_data()

        if not expired_data:

            logger.info("No expired data found")

            log_entry.status = "completed"
            log_entry.details = "No expired data found"

            return

        list_cid = expired_data.get("cids", [])

        if not list_cid:

            logger.info("No expired CIDs found")

            log_entry.status = "completed"
            log_entry.details = "No expired CIDs found"

            return

        logger.info("Found %s expired CIDs", len(list_cid))

        for cid in list_cid:

            try:

                # ----------------------------------
                # Normalize CID
                # ----------------------------------

                cid = (
                    cid.decode("utf-8").strip("\x00").strip()
                    if isinstance(cid, bytes)
                    else cid.strip()
                )

                logger.info("Processing CID: %s...", cid[:7])

                # ----------------------------------
                # Find matching capsule
                # ----------------------------------

                capsules = TimeCapsule.objects.filter(
                    cid=cid[-12:],
                    status="pending"
                )

                if not capsules.exists():

                    logger.warning(
                        "No pending capsule found for CID suffix: %s",
                        cid[-12:]
                    )

                    continue

                if capsules.count() == 1:

                    capsule = capsules.first()

                else:

                    current_time = now()

                    capsule = min(
                        capsules,
                        key=lambda record: abs(
                            (
                                record.storage_time
                                + timedelta(seconds=record.unlock_time)
                                - current_time
                            ).total_seconds()
                        )
                    )

                data = {
                    "cid": cid,
                    "email": capsule.email,
                    "decryption_pass": capsule.decryption_pass,
                    "storage_time": capsule.storage_time,
                    "file_ext": capsule.file_ext,
                    "file_mime": capsule.file_mime,
                }

                # ----------------------------------
                # Retrieve file from IPFS
                # ----------------------------------

                ipfs_client = get_ipfs_client()

                logger.info(
                    "Retrieving file from IPFS: %s...",
                    cid[:7]
                )

                file_dict = ipfs_client.get_file_by_cid(cid)

                # IMPORTANT:
                # Immediately delete IPFS file after retrieval.
                # This preserves your original workflow.

                deleted = ipfs_client.delete_file_by_cid(cid)

                if deleted:

                    logger.info(
                        "IPFS file deleted successfully: %s...",
                        cid[:7]
                    )

                else:

                    logger.warning(
                        "Failed to delete IPFS file: %s...",
                        cid[:7]
                    )

                # ----------------------------------
                # Check retrieved file
                # ----------------------------------

                if not file_dict:

                    logger.error(
                        "File retrieval failed for CID: %s...",
                        cid[:7]
                    )

                    capsule.status = "failed"
                    capsule.save(update_fields=["status"])

                    continue

                logger.info(
                    "File retrieved successfully: %s...",
                    cid[:7]
                )

                # ----------------------------------
                # Decrypt file
                # ----------------------------------

                utility_client = get_utility_client()

                decrypted_file = utility_client.decrypt_aes256_cbc(
                    file_dict["bytes"],
                    data["decryption_pass"]
                )

                if not decrypted_file:

                    logger.error(
                        "Decryption failed for CID: %s...",
                        cid[:7]
                    )

                    capsule.status = "failed"
                    capsule.save(update_fields=["status"])

                    continue

                file_dict["bytes"] = decrypted_file
                file_dict["mime_type"] = data["file_mime"]
                file_dict["ext"] = data["file_ext"]

                # ----------------------------------
                # Prepare email
                # ----------------------------------

                difference = utility_client.detailed_time_difference(
                    data["storage_time"]
                )

                logger.info(
                    "Sending email for CID: %s...",
                    cid[:7]
                )

                # ----------------------------------
                # Send email
                # ----------------------------------

                email_sent = send_email_with_attachment(
                    to_email=data["email"],
                    file_info=file_dict,
                    time=data["storage_time"],
                    time_difference=difference,
                )

                if not email_sent:

                    logger.error(
                        "Email delivery failed for CID: %s...",
                        cid[:7]
                    )

                    capsule.status = "failed"
                    capsule.save(update_fields=["status"])

                    continue

                # ----------------------------------
                # Update capsule status
                # ----------------------------------

                capsule.status = "sent"
                capsule.save(update_fields=["status"])

                logger.info(
                    "Email sent successfully for CID: %s...",
                    cid[:7]
                )

            except Exception:

                logger.exception(
                    "Error processing CID: %s",
                    str(cid)[:7]
                )

                raise

        log_entry.status = "completed"
        log_entry.details = "Task completed successfully"

    except Exception as exc:

        logger.exception("Notification task failed")

        log_entry.status = "failed"
        log_entry.details = str(exc)

        raise

    finally:

        log_entry.completed_at = timezone.now()
        log_entry.save()



# ==================================================
# CELERY NOTIFICATION WRAPPER
# ==================================================

@shared_task(
    bind=True,
    max_retries=3,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600
)
def run_send_notification(self):

    logger.info("Celery: starting send_notification")

    send_notification()

    logger.info("Celery: send_notification finished")

    return {
        "status": "ok"
    }


# ==================================================
# UPLOAD FILES TO IPFS AND BLOCKCHAIN
# ==================================================

@shared_task(serializer="json")
def do_uploads(file_id, capsule_id):

    logger.info(
        "Starting upload: file_id=%s, capsule_id=%s",
        file_id,
        capsule_id
    )

    contract = get_contract()
    ipfs_client = get_ipfs_client()

    # This retrieves and deletes the original database file.

    file_bytes = FileModel.get_and_delete(file_id)

    logger.info(
        "Retrieved file type=%s, size=%s bytes",
        type(file_bytes).__name__ if file_bytes is not None else None,
        len(file_bytes) if file_bytes is not None else 0
    )

    if not file_bytes:
        raise ValueError("File data is empty or missing")

    # ----------------------------------
    # Upload to IPFS
    # ----------------------------------

    cid = ipfs_client.upload_and_get_cid(file_bytes)

    if not cid:

        logger.error("IPFS upload failed")

        capsule = TimeCapsule.objects.get(id=capsule_id)

        capsule.status = "failed"
        capsule.save(update_fields=["status"])

        return {
            "status": "failed",
            "reason": "IPFS upload failed"
        }

    logger.info("File uploaded to IPFS: %s...", cid[:7])

    capsule = TimeCapsule.objects.get(id=capsule_id)

    # ----------------------------------
    # Store CID in database
    # ----------------------------------

    capsule.cid = cid[-12:]
    capsule.save(update_fields=["cid"])

    # ----------------------------------
    # Store CID on blockchain
    # ----------------------------------

    try:

        contract.store_data(
            cid,
            capsule.unlock_time
        )

        logger.info(
            "CID stored on blockchain: %s...",
            cid[:7]
        )

    except Exception:

        logger.exception(
            "Failed to store CID on blockchain: %s...",
            cid[:7]
        )

        try:

            ipfs_client.delete_file_by_cid(cid)

        except Exception:

            logger.exception(
                "Failed to delete IPFS file after blockchain error"
            )

        capsule.status = "failed"
        capsule.save(update_fields=["status"])

        raise

    return {
        "status": "success",
        "cid": cid
    }
