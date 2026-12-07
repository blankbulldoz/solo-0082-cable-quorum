import csv
from io import StringIO


def render(frames):
    output = StringIO(newline='')
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(('tick', 'status', 'side', 'port', 'peer', 'mbps', 'capacity_mbps', 'excess_mbps', 'flow_ids'))
    for frame in frames:
        tick, status = frame['tick'], frame['aggregate']['status']
        if not frame['loads']:
            writer.writerow((tick, status, '', '', '', '', '', '', ''))
        for load in frame['loads']:
            writer.writerow((tick, status, load['side'], load['port'], load['peer'], load['rate'],
                             load['capacity'], load['excess'], ' '.join(load['flows'])))
    return output.getvalue()
