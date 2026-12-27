"""SG-Transit-Bench: Singapore bus network design benchmark tools.

    sgtb.instance  load instances and route sets
    sgtb.od        hourly OD base layer, predefined periods and custom time windows
    sgtb.evaluate  score a route set
"""
from .instance import Instance, load_instance, read_routes, write_routes
