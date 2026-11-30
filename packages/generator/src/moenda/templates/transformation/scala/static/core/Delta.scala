package pipeline.core

import io.delta.tables.DeltaTable
import org.apache.spark.sql.{DataFrame, SparkSession}

/** Gravação na tabela Delta: carga inicial ou atualização por chave (upsert). */
object Delta {
  val TargetFileBytes: Long = 128L * 1024 * 1024

  /**
   * Grava df em path e devolve o que foi feito ("created" ou "merged").
   * Sem tabela no caminho: grava tudo, particionado. Com tabela: MERGE pela chave com <=> (nulo conta como valor);
   * linha existente tem tudo atualizado menos dh_inclusao. Depois gera o manifesto que o Athena lê.
   */
  def upsert(spark: SparkSession, df: DataFrame, path: String, keys: Seq[String], partitions: Seq[String],
             rowBytes: Int = 256): String = {
    spark.conf.set("spark.databricks.delta.schema.autoMerge.enabled", "true")
    val action =
      if (DeltaTable.isDeltaTable(spark, path)) {
        val on = keys.map(k => s"novo.`$k` <=> atual.`$k`").mkString(" AND ")
        val changes = df.columns.filterNot(_ == Frames.InsertedAt).map(c => s"`$c`" -> s"novo.`$c`").toMap
        DeltaTable.forPath(spark, path).as("atual")
          .merge(df.as("novo"), on)
          .whenMatched().updateExpr(changes)
          .whenNotMatched().insertAll()
          .execute()
        "merged"
      } else {
        df.write.format("delta").mode("overwrite")
          .option("maxRecordsPerFile", math.max(TargetFileBytes / math.max(rowBytes, 1), 1000L))
          .partitionBy(partitions: _*)
          .save(path)
        "created"
      }
    DeltaTable.forPath(spark, path).generate("symlink_format_manifest")
    action
  }
}
