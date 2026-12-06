"""Send a single player command to the authoritative game server."""

from emuvista_agent.http import request


def command(arguments, context):
    return request(context.tool_config['game'], '/command', method='POST',
                   body={'command': arguments['command']})
