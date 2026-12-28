"""Causal keypad comparison. Only the separate calibration set has labels."""
from math import exp
from statistics import mean


def centers(training):
    return [[mean(t[name] for t in training if (t["goal"] - 1)//stride % 3 == i)
             for i in range(3)] for name, stride in (("x", 1), ("y", 3))]


def normal(delta, sigma):
    return exp(-0.5 * (delta / sigma)**2)


def best(values):
    return max(range(3), key=values.__getitem__)


def axis(points, base):
    step = (base[2]-base[0])/2
    sigma = step*.22
    # A small bank of shifted and scaled layouts, with a chance of a
    # fresh grip at each tap. No feedback about which key was requested.
    layouts = []
    for shift in range(-4, 5):
        for scale in (.8, 1., 1.25, 1.55):
            row = [base[1]+step*shift*.18+(p-base[1])*scale for p in base]
            if 0 < row[0] and row[2] < 1:
                layouts.append((row, normal(shift, 2.1)*normal(scale-1, .24)))
    prior = [w/sum(b for _, b in layouts) for _, w in layouts]
    weights = prior[:]
    previous = None
    posterior = [1/3]*3
    for x in points:
        absolute = [normal(x-p, sigma) for p in base]
        likelihood = [0., 0., 0.]
        for j, (row, _) in enumerate(layouts):
            prob = [normal(x-p, sigma)+.002 for p in row]
            w = .80*weights[j]+.20*prior[j]
            weights[j] = w*sum(prob)
            for i in range(3):
                likelihood[i] += w*prob[i]
        total = sum(weights)
        weights = [w/total for w in weights]
        # Relative motion: marginalize the previous key rather than assuming
        # the preceding guess was correct. A floor allows sudden changes.
        relative = absolute[:]
        if previous is not None:
            for i in range(3):
                transition = sum(posterior[j]*normal((x-previous)-(base[i]-base[j]), sigma*1.25)
                                 for j in range(3))
                relative[i] = (absolute[i]+.00001)**.45 * (.035+transition)
        posterior = [v/sum(relative) for v in relative]
        previous = x
        yield min(2, int(x*3)), best(absolute), best(likelihood), best(relative)


def predict(points, calibration):
    columns = axis((x for x,y in points), calibration[0])
    rows = axis((y for x,y in points), calibration[1])
    return [[1+c+3*r for c,r in zip(cols,rows_)] for cols,rows_ in zip(columns, rows)]


def compare(taps, calibration):
    guesses = predict([(t["x"],t["y"]) for t in taps], calibration)
    hits = [sum(p[i]==t["goal"] for p,t in zip(guesses,taps)) for i in range(4)]
    return {"predictions":guesses, "hits":hits}
