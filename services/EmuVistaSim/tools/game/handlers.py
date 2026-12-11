"""Send a single player command to the authoritative game server."""

from emuvista_agent.http import ServiceHTTPError, request


def command(arguments, context):
    try:
        return request(context.tool_config['game'], '/command', method='POST',
                       body={'command': arguments['command']}, read_error=True)
    except ServiceHTTPError as exc:
        if exc.status == 503 and isinstance(exc.details, dict) and exc.details.get('error'):
            raise RuntimeError(exc.details['error']) from exc
        raise
