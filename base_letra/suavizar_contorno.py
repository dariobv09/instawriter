"""Suppress staircase noise in a closed outline without changing its advance."""
from bisect import bisect_right
from math import ceil, exp, hypot


def signed_area(points):
    return sum(x*ny-nx*y for (x,y),(nx,ny) in zip(points,points[1:]+points[:1]))/2


def inset_outline(points, distance):
    """Move the border toward the ink, including around counters."""
    result = []
    for i,(x,y) in enumerate(points):
        ax,ay = points[i-1]
        bx,by = points[(i+1)%len(points)]
        before,after = hypot(x-ax,y-ay),hypot(bx-x,by-y)
        if not before or not after:
            result.append((x,y))
            continue
        nx = (ay-y)/before+(y-by)/after
        ny = (x-ax)/before+(bx-x)/after
        length = hypot(nx,ny)
        factor = distance/max(1.35,length)
        result.append((x+nx*factor,y+ny*factor))
    return result


def simplify(points, tolerance):
    keep = {0, len(points)-1}
    pending = [(0,len(points)-1)]
    while pending:
        start,end = pending.pop()
        ax,ay = points[start]
        bx,by = points[end]
        dx,dy = bx-ax,by-ay
        length = dx*dx+dy*dy
        furthest = None
        threshold = tolerance*tolerance
        for i in range(start+1,end):
            x,y = points[i]
            fraction = min(1,max(0,((x-ax)*dx+(y-ay)*dy)/length)) if length else 0
            distance = (x-ax-fraction*dx)**2+(y-ay-fraction*dy)**2
            if distance > threshold:
                furthest,threshold = i,distance
        if furthest is not None:
            keep.add(furthest)
            pending.extend(((start,furthest),(furthest,end)))
    return [points[i] for i in sorted(keep)]


def smooth_outline(contour):
    """Resample by distance, smooth locally, then simplify the closed outline."""
    xs,ys = zip(*contour)
    span = min(max(xs)-min(xs),max(ys)-min(ys))
    if span < 1:
        return contour
    loop = [*contour,contour[0]]
    cumulative = [0.]
    for (x,y),(nx,ny) in zip(loop,loop[1:]):
        cumulative.append(cumulative[-1]+hypot(nx-x,ny-y))
    perimeter = cumulative[-1]
    count = max(8,ceil(perimeter/.55))
    step = perimeter/count
    samples = []
    for i in range(count):
        distance = i*step
        index = bisect_right(cumulative,distance)-1
        fraction = (distance-cumulative[index])/(cumulative[index+1]-cumulative[index])
        a,b = loop[index],loop[index+1]
        samples.append(tuple(x+(y-x)*fraction for x,y in zip(a,b)))
    sigma = min(1.05,max(.24,span*.15))
    radius = ceil(2.5*sigma/step)
    offsets = range(-radius,radius+1)
    weights = [exp(-.5*(i*step/sigma)**2) for i in offsets]
    total = sum(weights)
    points = [
        tuple(sum(samples[(j+i)%count][axis]*weight for i,weight in zip(offsets,weights))/total
              for axis in (0,1))
        for j in range(count)
    ]
    tolerance = min(.38,span*.055)
    halfway = count//2
    reduced = simplify(points[:halfway+1],tolerance)[:-1]
    reduced += simplify(points[halfway:]+points[:1],tolerance)[:-1]
    return reduced if len(reduced)>=4 else points
