#
# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM.
# All rights reserved.
# This file is part of the CO3093/CO3094 course.
#
# AsynapRous release
#
# The authors hereby grant to Licensee personal permission to use
# and modify the Licensed Source Code for the sole purpose of studying
# while attending the course
#

from .sampleapp import create_sampleapp

# TTTHERE — Lazy imports to avoid circular dependency issues
def create_chatapp(ip, port, tracker_url=None):
    from .chatapp import create_chatapp as _create
    _create(ip, port, tracker_url=tracker_url)

def create_tracker(ip, port):
    from .tracker import create_tracker as _create
    _create(ip, port)

def create_peer(ip, port, tracker_host, tracker_port):
    from .peer import create_peer as _create
    _create(ip, port, tracker_host, tracker_port)
# KTTHERE