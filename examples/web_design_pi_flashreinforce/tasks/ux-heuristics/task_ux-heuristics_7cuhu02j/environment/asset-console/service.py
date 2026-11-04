"""In-memory stand-in for the desk's asset API. No external storage."""
from copy import deepcopy

class AssetService:
    def __init__(self, fixture):
        self.assets = {a['id']: deepcopy(a) for a in fixture}
        self.history = []

    def list(self):
        return list(deepcopy(self.assets).values())

    def action(self, operation, ids, tag=''):
        if operation not in ('archive', 'restore', 'retag', 'purge'):
            raise ValueError('Choose archive, restore, retag or purge.')
        if not ids or any(i not in self.assets for i in ids):
            raise ValueError('Select records that are still in this session.')
        if operation == 'retag' and not tag.strip():
            raise ValueError('Enter a tag before applying it.')
        if operation == 'purge' and any(not self.assets[i]['archived'] for i in ids):
            raise ValueError('Only archived records can be purged. Archive them first.')
        before = {i:deepcopy(self.assets[i]) for i in ids}
        for i in ids:
            a = self.assets[i]
            if operation == 'archive':
                a['archived'] = True
            elif operation == 'restore':
                a['archived'] = False
            elif operation == 'retag':
                a['tags'] = sorted(set(a['tags'] + [tag.strip()]))
            elif operation == 'purge':
                # The recovery object is removed too; restore and undo cannot revive it.
                del self.assets[i]
        if operation == 'purge':
            self.history = [h for h in self.history if not set(h).intersection(ids)]
        else:
            self.history.append(before)
        return self.list()

    def undo(self):
        if not self.history:
            raise ValueError('There is no operation to undo.')
        self.assets.update(self.history.pop())
        return self.list()
