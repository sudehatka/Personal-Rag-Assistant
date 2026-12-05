"""Plug-and-play data source connectors."""

from app.connectors.base import BaseConnector, ConnectorRegistry, ParsedContent, RawRecord
from app.connectors.desktop import DesktopFolderConnector, DesktopWatcherService, get_desktop_watcher_service
from app.connectors.gmail import GmailConnector, get_gmail_connector
from app.connectors.google_auth import GoogleAuthManager, get_google_auth_manager
from app.connectors.google_drive import GoogleDriveConnector, get_google_drive_connector
from app.connectors.linkedin import LinkedInConnector
from app.connectors.local_file import LocalFileConnector
from app.connectors.outlook import OutlookConnector, get_outlook_connector

ConnectorRegistry.register(LocalFileConnector)
ConnectorRegistry.register(DesktopFolderConnector)
ConnectorRegistry.register(LinkedInConnector)
ConnectorRegistry.register(OutlookConnector)
ConnectorRegistry.register(GmailConnector)
ConnectorRegistry.register(GoogleDriveConnector)

__all__ = [
    "BaseConnector",
    "ConnectorRegistry",
    "DesktopFolderConnector",
    "DesktopWatcherService",
    "GmailConnector",
    "GoogleAuthManager",
    "GoogleDriveConnector",
    "LinkedInConnector",
    "LocalFileConnector",
    "OutlookConnector",
    "ParsedContent",
    "RawRecord",
    "get_desktop_watcher_service",
    "get_gmail_connector",
    "get_google_auth_manager",
    "get_google_drive_connector",
    "get_outlook_connector",
]
