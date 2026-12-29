"""Notify the existing private Mac receiver without blocking recap creation."""
import logging
import requests

from app.services.scout_feedback import FEEDBACK_PATH, feedback_destination

RECAP_REQUEST_PATH = '/internal/season-recap/request'


def notify_recap(ouid: str, month: str) -> None:
    destination = feedback_destination()
    if destination is None:
        return
    url = destination.url.removesuffix(FEEDBACK_PATH) + RECAP_REQUEST_PATH
    try:
        with requests.post(url, headers={'Authorization': 'Bearer ' + destination.key},
                           json={'ouid': ouid, 'active': month}, timeout=(0.5, 1.5), allow_redirects=False) as response:
            response.raise_for_status()
    except requests.RequestException:
        logging.getLogger(__name__).warning('Recap notification unavailable; scheduled collector will retry')
