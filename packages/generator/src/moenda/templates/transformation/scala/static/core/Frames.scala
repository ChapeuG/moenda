package pipeline.core

import org.apache.spark.sql.expressions.Window
import org.apache.spark.sql.functions._
import org.apache.spark.sql.{Column, DataFrame}

import java.sql.Timestamp

/** Passos sobre DataFrame usados pelos jobs, na ordem em que aparecem. */
object Frames {
  val InsertedAt = "dh_inclusao"
  val UpdatedAt = "dh_alteracao"

  /** Renomeia, recorta e converte todas as colunas num único select. */
  def conform(df: DataFrame, table: TableSpec): DataFrame = {
    val renames = table.renames
    val renamed = df.select(df.columns.map(c => col(s"`$c`").as(renames.getOrElse(c, c))): _*)
    val sliced = table.slices.foldLeft(renamed) { (acc, s) =>
      acc.withColumn(s.target, substring(col(s.parent), s.start, s.length))
    }
    val casts: Map[String, Column] =
      table.columns.map(c => c.target -> Casting.castExpr(c.target, c.dataType, c.cast, c.sourceFormat)).toMap ++
        table.slices.map(s => s.target -> Casting.castExpr(s.target, s.dataType, s.cast)).toMap
    sliced.select(sliced.columns.map(c => casts.getOrElse(c, col(c)).as(c)): _*)
  }

  /** Junta cada tabela de apoio ativa (pequena, por isso em broadcast) à tabela principal. */
  def addLookups(df: DataFrame, lookups: Seq[LookupSpec], root: String): DataFrame =
    lookups.filter(_.enabled).zipWithIndex.foldLeft(df) { case (acc, (lk, i)) =>
      val side = s"lk${i + 1}"
      val wanted = (lk.bring.keys ++ lk.on.keys ++ lk.fixed.keys).toSeq.distinct
      val other = acc.sparkSession.read.format("delta").load(Cloud.joinPath(root, lk.path))
        .select(wanted.map(c => col(c).as(s"${side}__$c")): _*)
      val conditions = lk.on.map { case (k, v) => col(s"${side}__$k") === col(v) }.toSeq ++
        lk.fixed.map { case (k, v) => col(s"${side}__$k") === lit(v) }.toSeq
      val joined = acc.join(broadcast(other), conditions.reduce(_ && _), lk.how)
      val kept = lk.bring.map { case (k, v) => col(s"${side}__$k").as(v) }.toSeq
      joined.select(acc.columns.map(col) ++ kept: _*)
    }

  /** Uma linha por chave: a de maior orderBy. row_number garante o resultado; dropDuplicates não. */
  def latestPerKey(df: DataFrame, keys: Seq[String], orderBy: String): DataFrame = {
    val rank = row_number().over(Window.partitionBy(keys.map(col): _*).orderBy(col(orderBy).desc_nulls_last))
    df.withColumn("__pos", rank).where(col("__pos") === 1).drop("__pos")
  }

  /** Colunas de controle da camada tratada. Na atualização, dh_inclusao não é sobrescrita (ver Delta.scala). */
  def stamp(df: DataFrame, at: Timestamp): DataFrame =
    df.withColumn(InsertedAt, lit(at)).withColumn(UpdatedAt, lit(at))
}
