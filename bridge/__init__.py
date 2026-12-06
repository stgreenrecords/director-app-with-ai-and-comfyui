"""Director bridge for ComfyUI.

A frontend-only extension: it adds no nodes and handles no credentials. It lets the Director app hand a prepared
job to the ComfyUI window the person is signed in to, which then queues it exactly as its own Run button would.
"""
NODE_CLASS_MAPPINGS = {}
WEB_DIRECTORY = './web'
__all__ = ['NODE_CLASS_MAPPINGS', 'WEB_DIRECTORY']
