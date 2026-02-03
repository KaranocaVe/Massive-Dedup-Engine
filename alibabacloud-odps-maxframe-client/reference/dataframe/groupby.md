# GroupBy

**Module:** maxframe.dataframe.groupby

GroupBy objects are returned by groupby calls:
`maxframe.dataframe.DataFrame.groupby`,
`maxframe.dataframe.Series.groupby`, etc.

## Indexing, iteration



**Module:** maxframe.dataframe.groupby



**Module:** maxframe.dataframe.groupby

## Function application

- `GroupBy.apply`
- `GroupBy.agg`
- `GroupBy.aggregate`
- `GroupBy.transform`

## Computations / descriptive stats

- `GroupBy.all`
- `GroupBy.any`
- `GroupBy.cumcount`
- `GroupBy.cummax`
- `GroupBy.cummean`
- `GroupBy.cummin`
- `GroupBy.cumprod`
- `GroupBy.cumsum`
- `GroupBy.count`
- `GroupBy.expanding`
- `GroupBy.max`
- `GroupBy.mean`
- `GroupBy.median`
- `GroupBy.min`
- `GroupBy.rolling`
- `GroupBy.size`
- `GroupBy.sem`
- `GroupBy.std`
- `GroupBy.sum`
- `GroupBy.var`

The following methods are available in both `SeriesGroupBy` and
`DataFrameGroupBy` objects, but may differ slightly, usually in that the
`DataFrameGroupBy` version usually permits the specification of an axis
argument, and often an argument indicating whether to restrict
application to columns of a specific data type.

- `DataFrameGroupBy.count`
- `DataFrameGroupBy.nunique`
- `DataFrameGroupBy.cummax`
- `DataFrameGroupBy.cummin`
- `DataFrameGroupBy.cumprod`
- `DataFrameGroupBy.cumsum`
- `DataFrameGroupBy.fillna`
- `DataFrameGroupBy.idxmax`
- `DataFrameGroupBy.idxmin`
- `DataFrameGroupBy.nunique`
- `DataFrameGroupBy.rank`
- `DataFrameGroupBy.sample`

The following methods are available only for `SeriesGroupBy` objects.



The following methods are available only for `DataFrameGroupBy` objects.



- `DataFrameGroupBy.mf.apply_chunk`