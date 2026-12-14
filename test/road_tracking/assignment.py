"""Optional one-to-one assignments, exact second-best gaps and local K-best search.

Each row has its own dummy (unmatched) column. Dummy permutations cannot create
fake alternative hypotheses. The rectangular assignment is equivalent to a
unit-capacity min-cost bipartite flow with optional unmatched row arcs.
"""
from dataclasses import dataclass
import heapq
import itertools
import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass(frozen=True)
class Solution:
    columns: tuple[int, ...]
    cost: float


def optional_matrix(costs, unmatched_cost):
    costs=np.asarray(costs,dtype=float)
    if costs.ndim!=2 or np.isnan(costs).any() or not np.isfinite(unmatched_cost):
        raise ValueError('Invalid association costs')
    n,m=costs.shape
    out=np.full((n,m+n),np.inf)
    out[:,:m]=costs
    out[np.arange(n),m+np.arange(n)]=unmatched_cost
    return out


def solve_matrix(matrix, forced=(), forbidden=frozenset()):
    matrix=np.asarray(matrix,float)
    n,m=matrix.shape
    if not n:return Solution((),0.)
    work=matrix.copy()
    for row,col in forbidden:work[row,col]=np.inf
    if len({col for _,col in forced})!=len(forced):return None
    for row,col in forced:
        value=work[row,col]
        work[row,:]=np.inf;work[:,col]=np.inf;work[row,col]=value
    try:rows,cols=linear_sum_assignment(work)
    except ValueError:return None
    if len(rows)!=n or not np.isfinite(work[rows,cols]).all():return None
    return Solution(tuple(int(c) for c in cols),float(matrix[rows,cols].sum()))


def best_and_second(costs, unmatched_cost):
    matrix=optional_matrix(costs,unmatched_cost)
    best=solve_matrix(matrix)
    alternatives=[solve_matrix(matrix,forbidden=frozenset({(r,c)})) for r,c in enumerate(best.columns)]
    second=min((s for s in alternatives if s is not None),key=lambda s:s.cost,default=None)
    return best,second


def k_best(costs,unmatched_cost,k):
    """Murty/Lawler disjoint partitions; exact K-best local feasible assignments."""
    if k<1:raise ValueError('k must be positive')
    matrix=optional_matrix(costs,unmatched_cost)
    serial=itertools.count();heap=[]
    first=solve_matrix(matrix)
    heapq.heappush(heap,(first.cost,next(serial),first,(),frozenset()))
    result=[];seen=set()
    while heap and len(result)<k:
        _,_,solution,forced,forbidden=heapq.heappop(heap)
        if solution.columns not in seen:
            result.append(solution);seen.add(solution.columns)
        prefix=list(forced)
        for row in range(len(forced),len(solution.columns)):
            col=solution.columns[row]
            blocked=forbidden|{(row,col)}
            candidate=solve_matrix(matrix,tuple(prefix),blocked)
            if candidate is not None:
                heapq.heappush(heap,(candidate.cost,next(serial),candidate,tuple(prefix),blocked))
            prefix.append((row,col))
    return result


def margins(costs,unmatched_cost):
    """Full global alternative gap plus row/column competitors for each match."""
    costs=np.asarray(costs,float);n,m=costs.shape
    matrix=optional_matrix(costs,unmatched_cost)
    best=solve_matrix(matrix)
    records=[]
    for row,col in enumerate(best.columns):
        if col>=m:continue
        row_options=np.delete(matrix[row],col)
        column_options=np.delete(costs[:,col],row)
        alternative=solve_matrix(matrix,forbidden=frozenset({(row,col)}))
        records.append(dict(row=row,col=col,cost=float(costs[row,col]),
            row_margin=float(row_options.min(initial=np.inf)-costs[row,col]),
            column_margin=float(min(column_options.min(initial=np.inf),unmatched_cost)-costs[row,col]),
            global_margin=None if alternative is None else float(alternative.cost-best.cost)))
    return best,records


def components(costs):
    """Connected finite-edge components; isolated rows require no hypotheses."""
    costs=np.asarray(costs,float)
    rows=set(np.flatnonzero(np.isfinite(costs).any(axis=1)))
    result=[]
    while rows:
        pending=[rows.pop()];rr=set(pending);cc=set()
        while pending:
            row=pending.pop()
            for col in np.flatnonzero(np.isfinite(costs[row])):
                if int(col) in cc:continue
                cc.add(int(col))
                linked=set(int(r) for r in np.flatnonzero(np.isfinite(costs[:,col])))
                new=linked-rr;rr.update(new);rows.difference_update(new);pending.extend(new)
        result.append((sorted(rr),sorted(cc)))
    return result
