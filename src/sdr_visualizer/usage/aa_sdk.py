"""Pinned AA matcher, independently characterized from CJA."""

import re


def prepare(projects, deny):
    from aanalytics2 import Analytics
    from aanalytics2.projects import Project

    client = object.__new__(Analytics)
    client.loggingEnabled = False
    client.segments = []
    client.calculatedMetrics = []
    client.projectsDetails = {}
    client.connector = deny
    client.getSegments = client.getCalculatedMetrics = client.getAllProjectDetails = deny
    parsed, excluded = [], False
    for project in projects:
        try:
            item = Project(project, rsidSuffix=False)
            item.to_dict()
            if item.reportType != "desktop":
                excluded = True
                continue
            parsed.append(item)
        except Exception:
            excluded = True
    return client, parsed, excluded


def find(client, projects, component):
    # The SDK reads an ID as a search pattern, even with regexUsed=False. Escape
    # it, so characters such as "(" and "." stand for themselves.
    pattern = re.escape(component["id"])
    found = client.findComponentsUsage(
        components=[pattern],
        projectDetails=projects,
        segments=[],
        calculatedMetrics=[],
        recursive=False,
        regexUsed=False,
        verbose=False,
        resetProjectDetails=False,
        rsidSuffix=False,
    )
    return {component["id"] if key == pattern else key: value for key, value in found.items()}
