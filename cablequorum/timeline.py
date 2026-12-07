def summarize(frame):
    aggregate = frame['aggregate']
    selected = aggregate['selected']
    return {
        'tick': frame['tick'], 'status': aggregate['status'], 'group': selected['id'] if selected else None,
        'members': len(selected['members']) if selected else 0,
        'capacity': selected['capacity'] if selected and aggregate['status'] == 'up' else 0,
        'offered': sum(flow['rate'] for flow in frame['flows']),
        'blocked': sum(flow['rate'] for flow in frame['flows'] if flow['status'] == 'blocked'),
        'excess': sum(row['excess'] for row in frame['loads']),
    }
